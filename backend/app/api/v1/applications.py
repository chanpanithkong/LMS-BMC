"""APP (§6.6) + CRA (§6.7): loan applications, credit assessment, approval decisions, policy exceptions, conditions.

Status changes go through action endpoints only (BR-APP-003). Every submission freezes a version (BR-APP-001).
Recommendations and decisions are separate records (BR-CRA-002). Approvers decide within their personal limit and
escalate otherwise (FR-CRA-007); the creator, the analyst and earlier approvers may not decide (FR-CRA-011).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, List, Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import Branch, User
from app.models.borrowers import Borrower
from app.models.collateral import CollateralAsset, CollateralLink, GuaranteeLink, Guarantor
from app.models.origination import (
    APPLICATION_TRANSITIONS, OPEN_APPLICATION_STATUSES, ApplicationComment, ApplicationCondition,
    ApplicationStatusHistory, ApplicationVersion, ApprovalDecision, CreditAssessment, Loan, LoanApplication,
    LoanStatusHistory, PolicyException,
)
from app.models.products import LoanProduct, LoanProductVersion
from app.schemas.common import ok
from app.services import origination as svc
from app.services.common import assert_transition, get_system_settings, next_document_number, paginate, record_audit_log

router = APIRouter(tags=["Loan Applications & Credit"])

FREQ = Literal["WEEKLY", "BIWEEKLY", "MONTHLY", "QUARTERLY", "AT_MATURITY"]
AMORT = Literal["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET"]
GRACE = Literal["NONE", "PRINCIPAL", "FULL_CAPITALISED"]
EDITABLE = ("DRAFT",)
LINKS_EDITABLE = ("DRAFT", "SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS", "PENDING_CREDIT_ASSESSMENT")
INELIGIBLE_BORROWER = ("BLACKLISTED", "DECEASED", "INACTIVE")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=7)).date()  # Asia/Phnom_Penh


def sod(message: str, message_km: str) -> AppException:
    return AppException(403, "SOD_VIOLATION", message, message_km)


# ----------------------------------------------------------------------------- schemas
class Item(BaseModel):
    label: str = Field(..., min_length=1, max_length=120)
    amount: Decimal = Field(..., ge=0)


class ApplicationIn(BaseModel):
    borrower_id: uuid.UUID
    product_id: uuid.UUID
    amount: Decimal = Field(..., gt=0)
    currency: Literal["USD", "KHR"] = "USD"
    term: int = Field(..., ge=1, le=600)
    frequency: Optional[FREQ] = None
    amortisation: Optional[AMORT] = None
    rate: Optional[Decimal] = Field(None, ge=0)
    grace_type: GRACE = "NONE"
    grace_periods: int = Field(0, ge=0, le=24)
    purpose: str = Field(..., min_length=3, max_length=1000)
    expected_disbursement_date: Optional[date] = None
    first_due_date: Optional[date] = None
    monthly_income: Optional[Decimal] = Field(None, ge=0)
    monthly_expenses: Optional[Decimal] = Field(None, ge=0)
    existing_installments: Optional[Decimal] = Field(None, ge=0)
    income_items: List[Item] = Field(default_factory=list)
    expense_items: List[Item] = Field(default_factory=list)
    debt_items: List[Item] = Field(default_factory=list)
    refinances_loan_id: Optional[uuid.UUID] = None  # FR-RST-009 (phase 9)


class ApplicationPatch(BaseModel):
    row_version: int
    amount: Optional[Decimal] = Field(None, gt=0)
    currency: Optional[Literal["USD", "KHR"]] = None
    term: Optional[int] = Field(None, ge=1, le=600)
    frequency: Optional[FREQ] = None
    amortisation: Optional[AMORT] = None
    rate: Optional[Decimal] = Field(None, ge=0)
    grace_type: Optional[GRACE] = None
    grace_periods: Optional[int] = Field(None, ge=0, le=24)
    purpose: Optional[str] = Field(None, min_length=3, max_length=1000)
    expected_disbursement_date: Optional[date] = None
    first_due_date: Optional[date] = None
    monthly_income: Optional[Decimal] = Field(None, ge=0)
    monthly_expenses: Optional[Decimal] = Field(None, ge=0)
    existing_installments: Optional[Decimal] = Field(None, ge=0)
    income_items: Optional[List[Item]] = None
    expense_items: Optional[List[Item]] = None
    debt_items: Optional[List[Item]] = None
    refinances_loan_id: Optional[uuid.UUID] = None


async def _check_refinance(db, borrower_id, loan_id, currency: str, app_id=None) -> None:
    from app.services import refinancing as rf
    if not await rf.enabled(db):
        raise conflict("FEATURE_DISABLED", "Refinancing is switched off (Organisation -> Feature modules)",
                       "មុខងាររៀបចំហិរញ្ញប្បទានឡើងវិញត្រូវបានបិទ")
    await rf.check_target(db, borrower_id, loan_id, currency, exclude_application=app_id)


class Reason(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class OptReason(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)


class WaiveIn(BaseModel):
    code: str
    reason: str = Field(..., min_length=3, max_length=500)


class CommentIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)
    visibility: Literal["ALL", "CREDIT"] = "ALL"


class CondIn(BaseModel):
    text: str = Field(..., min_length=3, max_length=500)
    stage: Literal["PRE_DISBURSEMENT", "POST_DISBURSEMENT"] = "PRE_DISBURSEMENT"


class CheckItem(BaseModel):
    item: str = Field(..., min_length=1, max_length=200)
    done: bool = False
    note: Optional[str] = Field(None, max_length=300)


class AssessmentIn(BaseModel):
    monthly_income: Decimal = Field(..., ge=0)
    monthly_expenses: Decimal = Field(..., ge=0)
    existing_installments: Decimal = Field(..., ge=0)
    evidence: Optional[str] = Field(None, max_length=2000)
    checklist: List[CheckItem] = Field(default_factory=list)
    risk_grade: Optional[Literal["A", "B", "C", "D", "E"]] = None
    recommendation: Optional[Literal["APPROVE", "APPROVE_WITH_CONDITIONS", "REJECT"]] = None
    recommended_amount: Optional[Decimal] = Field(None, gt=0)
    rationale: Optional[str] = Field(None, max_length=4000)
    proposed_conditions: List[CondIn] = Field(default_factory=list)


class DecisionIn(BaseModel):
    decision: Literal["APPROVE", "CONDITIONAL_APPROVE", "REJECT", "ESCALATE"]
    reason: Optional[str] = Field(None, max_length=2000)
    amount: Optional[Decimal] = Field(None, gt=0)  # counter-offer within authority (CRA A2)
    term: Optional[int] = Field(None, ge=1, le=600)
    rate: Optional[Decimal] = Field(None, ge=0)
    conditions: List[CondIn] = Field(default_factory=list)


class ExceptionDecision(BaseModel):
    approve: bool
    reason: str = Field(..., min_length=3, max_length=1000)


class Justify(BaseModel):
    justification: str = Field(..., min_length=3, max_length=2000)


class FulfilIn(BaseModel):
    note: Optional[str] = Field(None, max_length=500)
    waive: bool = False


# ----------------------------------------------------------------------------- helpers
async def _names(db: AsyncSession) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


async def _load(db: AsyncSession, app_id: uuid.UUID, user: CurrentUser) -> LoanApplication:
    a = (await db.execute(
        select(LoanApplication).where(LoanApplication.id == app_id).options(
            selectinload(LoanApplication.versions), selectinload(LoanApplication.history),
            selectinload(LoanApplication.comments), selectinload(LoanApplication.assessments),
            selectinload(LoanApplication.decisions), selectinload(LoanApplication.conditions),
            selectinload(LoanApplication.exceptions))
    )).scalar_one_or_none()
    if not a:
        raise not_found("Application")
    ensure_in_scope(user, a.branch_id, "Application")
    return a


async def _version(db: AsyncSession, version_id: uuid.UUID) -> LoanProductVersion:
    v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == version_id))).scalar_one_or_none()
    if not v:
        raise not_found("Product version")
    return v


async def _borrower(db: AsyncSession, borrower_id: uuid.UUID) -> Borrower:
    b = (await db.execute(select(Borrower).where(Borrower.id == borrower_id)
                          .options(selectinload(Borrower.incomes), selectinload(Borrower.liabilities)))).scalar_one_or_none()
    if not b:
        raise not_found("Borrower")
    return b


async def _audit(db, request, user, action, entity_id, old=None, new=None, reason=None, entity="LoanApplication"):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _move(db, request, user: CurrentUser, a: LoanApplication, target: str, action: str, reason: Optional[str] = None) -> None:
    """Transition + status history + audit in one place (FR-APP-008, FR-APP-012)."""
    prev = a.status
    assert_transition(APPLICATION_TRANSITIONS, prev, target, "Application")
    a.status = target
    a.status_reason = reason
    a.last_activity_at = _now()
    a.row_version += 1
    a.history.append(ApplicationStatusHistory(from_status=prev, to_status=target, action=action, reason=reason,
                                              version_no=a.current_version, created_by=user.id))
    await _audit(db, request, user, action, a.id, {"status": prev}, {"status": target}, reason)


def _sum(items: list) -> Optional[Decimal]:
    return sum((Decimal(str(i.amount if hasattr(i, "amount") else i["amount"])) for i in items), Decimal(0)) if items else None


def _monthly(amount: Decimal, freq: str) -> Decimal:
    return {"WEEKLY": amount * 52 / 12, "ANNUAL": amount / 12}.get(freq, amount)


def _terms_errors(a: LoanApplication, v: LoanProductVersion) -> list[dict]:
    """Hard limits checked at submission (AT-APP-01)."""
    errs = []
    lim = (v.limits or {}).get(a.currency)
    if not lim:
        errs.append({"code": "CURRENCY_NOT_PERMITTED", "field": "currency", "message": f"{a.currency} is not permitted by this product",
                     "message_km": f"ផលិតផលនេះមិនអនុញ្ញាត {a.currency}"})
    elif not (Decimal(str(lim["min"])) <= Decimal(a.amount) <= Decimal(str(lim["max"]))):
        errs.append({"code": "AMOUNT_OUT_OF_RANGE", "field": "amount",
                     "message": f"Amount must be between {lim['min']} and {lim['max']} {a.currency}",
                     "message_km": f"ចំនួនទឹកប្រាក់ត្រូវស្ថិតចន្លោះ {lim['min']} និង {lim['max']} {a.currency}"})
    if not (v.min_term <= a.term <= v.max_term):
        errs.append({"code": "TERM_OUT_OF_RANGE", "field": "term", "message": f"Term must be {v.min_term}–{v.max_term}",
                     "message_km": f"រយៈពេលត្រូវស្ថិតចន្លោះ {v.min_term}–{v.max_term}"})
    if a.frequency not in v.frequencies:
        errs.append({"code": "FREQUENCY_NOT_PERMITTED", "field": "frequency", "message": f"{a.frequency} is not enabled for this product",
                     "message_km": "ភាពញឹកញាប់នេះមិនត្រូវបានបើក"})
    if a.amortisation not in v.amortisations:
        errs.append({"code": "METHOD_NOT_PERMITTED", "field": "amortisation", "message": f"{a.amortisation} is not enabled for this product",
                     "message_km": "វិធីសងនេះមិនត្រូវបានបើក"})
    if a.grace_periods and (a.grace_type not in v.grace_types or a.grace_periods > v.max_grace_periods):
        errs.append({"code": "GRACE_NOT_PERMITTED", "field": "grace_periods", "message": "Requested grace exceeds the product rule",
                     "message_km": "រយៈពេលអនុគ្រោះលើសច្បាប់ផលិតផល"})
    return errs


def _raise_terms(errs: list[dict]) -> None:
    if errs:
        first = errs[0]
        raise unprocessable(first["code"], first["message"], first["message_km"], errs)


async def _schedule(db, a: LoanApplication, v: LoanProductVersion, amount=None, term=None, rate=None) -> dict:
    return await svc.schedule_for(db, v, amount=Decimal(amount if amount is not None else a.amount), currency=a.currency,
                                  term=term or a.term, frequency=a.frequency, amortisation=a.amortisation,
                                  rate=Decimal(rate if rate is not None else a.rate), grace_type=a.grace_type,
                                  grace_periods=a.grace_periods, disbursement_date=a.expected_disbursement_date,
                                  first_due_date=a.first_due_date, branch_id=a.branch_id)


async def _sync_exceptions(db, a: LoanApplication, found: list[dict]) -> None:
    """Add newly detected deviations; earlier records (and their decisions) are kept."""
    have = {e.code for e in a.exceptions if e.status in ("PENDING", "APPROVED")}
    for f in found:
        if f["code"] not in have:
            a.exceptions.append(PolicyException(code=f["code"], message=f["message"], message_km=f.get("message_km"), status="PENDING"))


def _round_decisions(a: LoanApplication) -> list[ApprovalDecision]:
    """Decisions of the current approval round (since the latest submitted assessment)."""
    sub = [x for x in a.assessments if x.status == "SUBMITTED"]
    since = _naive(sub[-1].submitted_at) if sub else None
    return [d for d in a.decisions if since is None or _naive(d.created_at or _now()) >= since]


def _naive(d: Optional[datetime]) -> Optional[datetime]:
    """SQLite returns naive UTC datetimes; compare everything as naive UTC."""
    if d is None:
        return None
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def _actions(a: LoanApplication, user: CurrentUser) -> list[str]:
    can = user.has_permission
    s = a.status
    out = []
    if s == "DRAFT" and can("applications", "update"):
        out += ["edit", "submit"]
    if s == "SUBMITTED" and can("applications", "process"):
        out.append("start_review")
    if s == "UNDER_REVIEW":
        if can("applications", "process"):
            out.append("request_documents")
        if can("applications", "approve"):
            out.append("complete_review")
    if s == "PENDING_DOCUMENTS" and can("applications", "update"):
        out.append("documents_provided")
    if s in ("SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS") and can("applications", "approve"):
        out.append("waive_document")
    if s == "PENDING_CREDIT_ASSESSMENT" and can("assessments", "update"):
        out += ["assess", "request_documents"]
    if s == "PENDING_APPROVAL" and (can("approvals", "approve") or can("approvals", "reject")):
        out.append("decide")
    if s in OPEN_APPLICATION_STATUSES and can("applications", "cancel"):
        out.append("withdraw")
    if s == "REJECTED" and can("applications", "create"):
        out.append("resubmit")
    if s in LINKS_EDITABLE and can("collateral", "update"):
        out.append("link_security")
    return out


def _dec(d: Optional[Decimal]) -> Optional[str]:
    return None if d is None else str(d)


def _summary(a: LoanApplication, borrowers: dict, products: dict, branches: dict, names: dict) -> dict:
    b = borrowers.get(a.borrower_id)
    p = products.get(a.product_id)
    br = branches.get(a.branch_id)
    return {
        "id": str(a.id), "reference": a.reference, "status": a.status, "status_reason": a.status_reason,
        "borrower_id": str(a.borrower_id), "borrower_code": b.customer_code if b else None,
        "borrower_name_en": b.name_en if b else None, "borrower_name_km": b.name_km if b else None,
        "product_id": str(a.product_id), "product_code": p.code if p else None, "product_name_en": p.name_en if p else None,
        "product_name_km": p.name_km if p else None, "branch_id": str(a.branch_id), "branch_code": br.code if br else None,
        "amount": str(a.amount), "currency": a.currency, "term": a.term, "frequency": a.frequency,
        "current_version": a.current_version, "required_role": a.required_role, "approval_level": a.approval_level,
        "approved_amount": _dec(a.approved_amount), "loan_id": str(a.loan_id) if a.loan_id else None,
        "created_by": names.get(a.created_by), "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
    }


async def _lookups(db: AsyncSession, apps: list[LoanApplication]) -> tuple[dict, dict, dict, dict]:
    bids = {a.borrower_id for a in apps}
    pids = {a.product_id for a in apps}
    borrowers = {b.id: b for b in (await db.execute(select(Borrower).where(Borrower.id.in_(bids)))).scalars().all()} if bids else {}
    products = {p.id: p for p in (await db.execute(select(LoanProduct).where(LoanProduct.id.in_(pids)))).scalars().all()} if pids else {}
    branches = {b.id: b for b in (await db.execute(select(Branch))).scalars().all()}
    return borrowers, products, branches, await _names(db)


def _assessment(x: CreditAssessment, names: dict) -> dict:
    return {
        "id": str(x.id), "version_no": x.version_no, "application_version_no": x.application_version_no, "status": x.status,
        "currency": x.currency, "monthly_income": str(x.monthly_income), "monthly_expenses": str(x.monthly_expenses),
        "existing_installments": str(x.existing_installments), "proposed_installment": str(x.proposed_installment),
        "net_disposable_income": str(x.net_disposable_income), "dsr_pct": _dec(x.dsr_pct), "capacity_pct": _dec(x.capacity_pct),
        "evidence": x.evidence, "rule_version": x.rule_version, "rule_results": x.rule_results, "checklist": x.checklist,
        "risk_grade": x.risk_grade, "suggested_grade": x.suggested_grade, "recommendation": x.recommendation,
        "recommended_amount": _dec(x.recommended_amount), "rationale": x.rationale,
        "proposed_conditions": x.proposed_conditions, "analyst": names.get(x.created_by),
        "submitted_by": names.get(x.submitted_by), "submitted_at": x.submitted_at.isoformat() if x.submitted_at else None,
        "created_at": x.created_at.isoformat(),
    }


def _decision(d: ApprovalDecision, names: dict) -> dict:
    return {"id": str(d.id), "level_no": d.level_no, "decision": d.decision, "outcome": d.outcome, "role_code": d.role_code,
            "approver_limit": _dec(d.approver_limit), "amount": str(d.amount), "currency": d.currency, "term": d.term,
            "rate": str(d.rate), "reason": d.reason, "conditions": d.conditions, "previous_status": d.previous_status,
            "application_version_no": d.application_version_no, "assessment_version_no": d.assessment_version_no,
            "decided_by": names.get(d.created_by), "decided_at": d.created_at.isoformat()}


async def _detail(db: AsyncSession, a: LoanApplication, user: CurrentUser) -> dict:
    borrowers, products, branches, names = await _lookups(db, [a])
    v = await _version(db, a.product_version_id)
    b = borrowers.get(a.borrower_id)
    out = _summary(a, borrowers, products, branches, names)
    credit_view = user.has_permission("assessments", "view") or user.has_permission("approvals", "view")
    checklist = await svc.document_checklist(db, a, v)
    coll = (await db.execute(select(CollateralLink, CollateralAsset).join(CollateralAsset, CollateralAsset.id == CollateralLink.asset_id)
                             .where(CollateralLink.application_id == a.id))).all()
    guar = (await db.execute(select(GuaranteeLink, Guarantor).join(Guarantor, Guarantor.id == GuaranteeLink.guarantor_id)
                             .where(GuaranteeLink.application_id == a.id))).all()
    # FR-CRA-003 internal history: the borrower's other applications and loans.
    others = (await db.execute(select(LoanApplication).where(LoanApplication.borrower_id == a.borrower_id, LoanApplication.id != a.id)
                               .order_by(LoanApplication.created_at.desc()))).scalars().all()
    loans = (await db.execute(select(Loan).where(Loan.borrower_id == a.borrower_id))).scalars().all()
    pledged = sum((Decimal(l.pledged_value) for l, _ in coll if l.status in ("PROPOSED", "PLEDGED") and l.currency == a.currency), Decimal(0))
    out.update({
        "row_version": a.row_version, "amortisation": a.amortisation, "rate": str(a.rate), "rate_unit": v.rate_unit,
        "interest_method": v.interest_method, "day_count": v.day_count, "grace_type": a.grace_type,
        "grace_periods": a.grace_periods, "purpose": a.purpose,
        "refinances": next(({"loan_id": str(l.id), "account_no": l.account_no, "status": l.status} for l in loans
                            if l.id == a.refinances_loan_id), None),
        "expected_disbursement_date": a.expected_disbursement_date.isoformat(),
        "first_due_date": a.first_due_date.isoformat() if a.first_due_date else None,
        "monthly_income": str(a.monthly_income), "monthly_expenses": str(a.monthly_expenses),
        "existing_installments": str(a.existing_installments), "income_items": a.income_items,
        "expense_items": a.expense_items, "debt_items": a.debt_items, "preliminary": a.preliminary,
        "approved_term": a.approved_term, "approved_rate": _dec(a.approved_rate),
        "product_version": {"id": str(v.id), "version_no": v.version_no, "status": v.status, "limits": v.limits,
                            "min_term": v.min_term, "max_term": v.max_term, "frequencies": v.frequencies,
                            "amortisations": v.amortisations, "grace_types": v.grace_types, "max_grace_periods": v.max_grace_periods,
                            "min_rate": str(v.min_rate), "max_rate": str(v.max_rate), "default_rate": str(v.default_rate),
                            "required_documents": v.required_documents, "collateral": v.collateral, "guarantor": v.guarantor,
                            "approval_matrix": v.approval_matrix, "eligibility": v.eligibility},
        "borrower": {"id": str(b.id), "customer_code": b.customer_code, "name_en": b.name_en, "name_km": b.name_km,
                     "borrower_type": b.borrower_type, "status": b.status, "phone": b.phone} if b else None,
        "documents": checklist, "missing_documents": svc.missing_documents(checklist),
        "versions": [{"version_no": x.version_no, "snapshot": x.snapshot, "submitted_by": names.get(x.created_by),
                      "submitted_at": x.created_at.isoformat()} for x in a.versions],
        "history": [{"from_status": h.from_status, "to_status": h.to_status, "action": h.action, "reason": h.reason,
                     "version_no": h.version_no, "by": names.get(h.created_by), "at": h.created_at.isoformat()} for h in a.history],
        "comments": [{"id": str(c.id), "stage": c.stage, "visibility": c.visibility, "body": c.body, "by": names.get(c.created_by),
                      "at": c.created_at.isoformat()} for c in a.comments if c.visibility == "ALL" or credit_view],
        "assessments": [_assessment(x, names) for x in a.assessments] if credit_view else [],
        "decisions": [_decision(d, names) for d in a.decisions],
        "conditions": [{"id": str(c.id), "text": c.text, "stage": c.stage, "status": c.status, "note": c.note,
                        "fulfilled_by": names.get(c.fulfilled_by), "fulfilled_at": c.fulfilled_at.isoformat() if c.fulfilled_at else None}
                       for c in a.conditions],
        "exceptions": [{"id": str(e.id), "code": e.code, "message": e.message, "message_km": e.message_km, "status": e.status,
                        "justification": e.justification, "decided_by": names.get(e.decided_by),
                        "decided_at": e.decided_at.isoformat() if e.decided_at else None, "decision_reason": e.decision_reason}
                       for e in a.exceptions],
        "collateral": [{"link_id": str(l.id), "asset_id": str(s.id), "code": s.code, "collateral_type": s.collateral_type,
                        "identifier": s.identifier, "description": s.description, "asset_status": s.status,
                        "current_value": _dec(s.current_value), "value_currency": s.currency,
                        "pledged_value": str(l.pledged_value), "currency": l.currency, "status": l.status,
                        "cross_collateral": l.cross_collateral} for l, s in coll],
        "coverage_pct": str(svc.q2(pledged * 100 / Decimal(a.amount))) if coll and a.amount else None,
        "guarantors": [{"link_id": str(l.id), "guarantor_id": str(g.id), "name_en": g.name_en, "name_km": g.name_km,
                        "phone": g.phone, "relationship": l.relationship_, "amount": _dec(l.amount), "currency": l.currency,
                        "scope": l.scope, "status": l.status} for l, g in guar],
        "credit_history": {
            "applications": [{"id": str(o.id), "reference": o.reference, "status": o.status, "amount": str(o.amount),
                              "currency": o.currency, "created_at": o.created_at.isoformat()} for o in others],
            "loans": [{"id": str(l.id), "account_no": l.account_no, "status": l.status, "principal": str(l.principal),
                       "currency": l.currency} for l in loans],
            "external": None,  # credit bureau: Phase 7, only where authorised and consented (V-07)
        },
        "actions": _actions(a, user),
        "my_limit": {"USD": str(user.user.approval_limit_usd), "KHR": str(user.user.approval_limit_khr)},
    })
    return out


# ----------------------------------------------------------------------------- list / create / edit
@router.get("/loan-applications")
async def list_applications(
    q: Optional[str] = None, status: Optional[str] = None, branch_id: Optional[uuid.UUID] = None,
    borrower_id: Optional[uuid.UUID] = None, mine: bool = False, page: int = 1, page_size: int = 25,
    current_user: CurrentUser = Depends(require_permission("applications", "view")), db: AsyncSession = Depends(get_db),
):
    stmt = select(LoanApplication)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(LoanApplication.branch_id == scope)
    elif branch_id:
        stmt = stmt.where(LoanApplication.branch_id == branch_id)
    if status:
        stmt = stmt.where(LoanApplication.status.in_(status.split(",")))
    if borrower_id:
        stmt = stmt.where(LoanApplication.borrower_id == borrower_id)
    if mine:
        stmt = stmt.where(LoanApplication.created_by == current_user.id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.join(Borrower, Borrower.id == LoanApplication.borrower_id).where(
            or_(LoanApplication.reference.ilike(like), Borrower.customer_code.ilike(like), Borrower.name_en.ilike(like),
                Borrower.name_km.ilike(like)))
    stmt = stmt.order_by(LoanApplication.updated_at.desc())
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    lk = await _lookups(db, list(rows))
    return ok([_summary(a, *lk) for a in rows], page=page, page_size=page_size, total=total)


@router.get("/loan-applications/stats")
async def application_stats(current_user: CurrentUser = Depends(require_permission("applications", "view")),
                            db: AsyncSession = Depends(get_db)):
    stmt = select(LoanApplication.status, func.count()).group_by(LoanApplication.status)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(LoanApplication.branch_id == scope)
    return ok({s: n for s, n in (await db.execute(stmt)).all()})


@router.post("/loan-applications", status_code=201)
async def create_application(payload: ApplicationIn, request: Request,
                             current_user: CurrentUser = Depends(require_permission("applications", "create")),
                             db: AsyncSession = Depends(get_db)):
    b = await _borrower(db, payload.borrower_id)
    ensure_in_scope(current_user, b.branch_id, "Borrower")
    if b.status in INELIGIBLE_BORROWER:
        raise conflict("BORROWER_NOT_ELIGIBLE", f"Borrower status {b.status} does not allow new applications",
                       "ស្ថានភាពអ្នកខ្ចីមិនអនុញ្ញាតឱ្យដាក់ពាក្យថ្មី")
    if b.duplicate_review == "PENDING":
        raise conflict("DUPLICATE_REVIEW_PENDING", "The borrower is waiting for duplicate review",
                       "អ្នកខ្ចីកំពុងរង់ចាំការពិនិត្យទិន្នន័យស្ទួន")
    p = (await db.execute(select(LoanProduct).where(LoanProduct.id == payload.product_id).options(selectinload(LoanProduct.versions)))).scalar_one_or_none()
    if not p or p.status != "ACTIVE":
        raise conflict("PRODUCT_NOT_AVAILABLE", "The product is not available for new applications", "ផលិតផលមិនអាចប្រើបាន")
    if p.product_type == "PAWN_BACKED":
        raise conflict("PRODUCT_NOT_AVAILABLE", "Pawn loans are issued from the Pawn page (inspection and ticket)", "ប្រាក់កម្ចីបញ្ចាំចេញពីទំព័របញ្ចាំ")
    from app.api.v1.products import current_version

    v = current_version(p, _today())
    if not v:
        raise conflict("PRODUCT_NOT_AVAILABLE", "The product has no active version", "ផលិតផលមិនមានកំណែសកម្ម")
    if payload.currency not in (v.limits or {}):
        raise unprocessable("CURRENCY_NOT_PERMITTED", f"{payload.currency} is not permitted by this product",
                            f"ផលិតផលនេះមិនអនុញ្ញាត {payload.currency}")
    # FR-APP-002: start from the borrower's recorded income and debts in the application currency.
    inc = payload.monthly_income
    if inc is None:
        inc = sum((_monthly(Decimal(i.amount), i.frequency) for i in b.incomes if i.currency == payload.currency), Decimal(0))
    debts = payload.existing_installments
    if debts is None:
        debts = sum((_monthly(Decimal(x.installment), x.frequency) for x in b.liabilities if x.currency == payload.currency), Decimal(0))
    if payload.refinances_loan_id:
        await _check_refinance(db, b.id, payload.refinances_loan_id, payload.currency)
    a = LoanApplication(
        borrower_id=b.id, branch_id=b.branch_id, product_id=p.id, product_version_id=v.id, status="DRAFT",
        refinances_loan_id=payload.refinances_loan_id,
        amount=payload.amount, currency=payload.currency, term=payload.term, frequency=payload.frequency or v.frequencies[0],
        amortisation=payload.amortisation or v.amortisations[0],
        rate=payload.rate if payload.rate is not None else Decimal(v.default_rate), grace_type=payload.grace_type,
        grace_periods=payload.grace_periods, purpose=payload.purpose,
        expected_disbursement_date=payload.expected_disbursement_date or _today() + timedelta(days=7),
        first_due_date=payload.first_due_date, monthly_income=svc.q2(inc),
        monthly_expenses=svc.q2(payload.monthly_expenses or _sum(payload.expense_items) or Decimal(0)),
        existing_installments=svc.q2(debts), income_items=[i.model_dump(mode="json") for i in payload.income_items],
        expense_items=[i.model_dump(mode="json") for i in payload.expense_items],
        debt_items=[i.model_dump(mode="json") for i in payload.debt_items], created_by=current_user.id,
        last_activity_at=_now(), versions=[], history=[], comments=[], assessments=[], decisions=[], conditions=[], exceptions=[],
    )
    a.history.append(ApplicationStatusHistory(from_status=None, to_status="DRAFT", action="CREATE", created_by=current_user.id))
    db.add(a)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", a.id, None,
                 {"borrower": b.customer_code, "product": p.code, "amount": a.amount, "currency": a.currency, "term": a.term})
    await db.commit()
    return ok(await _detail(db, await _load(db, a.id, current_user), current_user))


@router.get("/loan-applications/{app_id}")
async def get_application(app_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("applications", "view")),
                          db: AsyncSession = Depends(get_db)):
    return ok(await _detail(db, await _load(db, app_id, current_user), current_user))


@router.patch("/loan-applications/{app_id}")
async def update_application(app_id: uuid.UUID, payload: ApplicationPatch, request: Request,
                             current_user: CurrentUser = Depends(require_permission("applications", "update")),
                             db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    if a.status not in EDITABLE:
        raise conflict("APPLICATION_NOT_EDITABLE", "Only draft applications can be changed; submitted versions are kept",
                       "អាចកែបានតែពាក្យសេចក្តីព្រាង; កំណែដែលបានដាក់ត្រូវរក្សាទុក")
    if payload.row_version != a.row_version:
        raise conflict("STALE_RECORD", "This application was changed by someone else; reload and try again",
                       "ពាក្យនេះត្រូវបានកែដោយអ្នកផ្សេង; សូមផ្ទុកឡើងវិញ")
    data = payload.model_dump(exclude_unset=True, exclude={"row_version"})
    if data.get("refinances_loan_id"):
        await _check_refinance(db, a.borrower_id, data["refinances_loan_id"], data.get("currency") or a.currency, a.id)
    old = {k: getattr(a, k) for k in data}
    for k, val in data.items():
        if k.endswith("_items"):
            val = [Item(**i).model_dump(mode="json") if isinstance(i, dict) else i for i in (val or [])]
        setattr(a, k, val)
    a.row_version += 1
    a.last_activity_at = _now()
    await _audit(db, request, current_user, "UPDATE", a.id, old, data)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/preview")
async def preliminary(app_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("applications", "view")),
                      db: AsyncSession = Depends(get_db)):
    """FR-APP-005: preliminary installment and DSR, for information before submission."""
    a = await _load(db, app_id, current_user)
    v = await _version(db, a.product_version_id)
    sched = await _schedule(db, a, v)
    proposed = svc.monthly_equivalent(sched, a.frequency, a.term)
    m = svc.affordability(Decimal(a.monthly_income), Decimal(a.monthly_expenses), Decimal(a.existing_installments), proposed)
    prelim = {k: (str(x) if x is not None else None) for k, x in m.items()}
    prelim.update({"calculated_at": _now().isoformat(), "regular_installment": sched["regular_installment"]})
    if a.status == "DRAFT":
        a.preliminary = prelim
    await db.commit()
    return ok({"schedule": sched, "affordability": prelim, "terms_errors": _terms_errors(a, v)})


# ----------------------------------------------------------------------------- workflow (APP)
@router.post("/loan-applications/{app_id}/submit")
async def submit(app_id: uuid.UUID, request: Request,
                 current_user: CurrentUser = Depends(require_permission("applications", "create")),
                 db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    assert_transition(APPLICATION_TRANSITIONS, a.status, "SUBMITTED", "Application")
    # The draft follows the product version in force on the submission date (a version approved for a
    # future date leaves the earlier one in force until then); the submitted snapshot freezes it.
    from app.api.v1.products import current_version

    prod = (await db.execute(select(LoanProduct).where(LoanProduct.id == a.product_id)
                             .options(selectinload(LoanProduct.versions)))).scalar_one()
    v = current_version(prod, _today()) if prod.status == "ACTIVE" else None
    if v is None:
        raise conflict("PRODUCT_VERSION_NOT_ACTIVE", "The product is no longer available for new applications",
                       "ផលិតផលនេះលែងអាចប្រើសម្រាប់ពាក្យស្នើសុំថ្មី")
    a.product_version_id = v.id
    _raise_terms(_terms_errors(a, v))  # AT-APP-01
    b = await _borrower(db, a.borrower_id)
    sched = await _schedule(db, a, v)
    if not a.reference:
        a.reference = await next_document_number(db, "APPLICATION", "APP")  # FR-APP-006
    a.current_version += 1
    proposed = svc.monthly_equivalent(sched, a.frequency, a.term)
    m = svc.affordability(Decimal(a.monthly_income), Decimal(a.monthly_expenses), Decimal(a.existing_installments), proposed)
    coll = (await db.execute(select(CollateralLink).where(CollateralLink.application_id == a.id))).scalars().all()
    guar = (await db.execute(select(GuaranteeLink).where(GuaranteeLink.application_id == a.id))).scalars().all()
    # FR-APP-007 / BR-APP-001: the frozen snapshot of what was submitted.
    snap = {
        "reference": a.reference, "product_version_id": str(v.id), "product_version_no": v.version_no,
        "borrower_id": str(b.id), "customer_code": b.customer_code, "borrower_name_en": b.name_en,
        "amount": str(a.amount), "currency": a.currency, "term": a.term, "frequency": a.frequency,
        "amortisation": a.amortisation, "rate": str(a.rate), "rate_unit": v.rate_unit, "interest_method": v.interest_method,
        "grace_type": a.grace_type, "grace_periods": a.grace_periods, "purpose": a.purpose,
        "expected_disbursement_date": a.expected_disbursement_date.isoformat(),
        "first_due_date": a.first_due_date.isoformat() if a.first_due_date else None,
        "monthly_income": str(a.monthly_income), "monthly_expenses": str(a.monthly_expenses),
        "existing_installments": str(a.existing_installments), "income_items": a.income_items,
        "expense_items": a.expense_items, "debt_items": a.debt_items,
        "collateral": [{"asset_id": str(c.asset_id), "pledged_value": str(c.pledged_value), "currency": c.currency} for c in coll],
        "guarantors": [{"guarantor_id": str(g.guarantor_id), "amount": _dec(g.amount), "scope": g.scope} for g in guar],
        "affordability": {k: (str(x) if x is not None else None) for k, x in m.items()},
        "regular_installment": sched["regular_installment"], "total_interest": sched["total_interest"],
        "maturity_date": sched["maturity_date"],
    }
    a.versions.append(ApplicationVersion(version_no=a.current_version, snapshot=snap, created_by=current_user.id))
    await _sync_exceptions(db, a, await svc.detect_exceptions(db, a, v, b))
    a.approval_level = 0
    await _move(db, request, current_user, a, "SUBMITTED", "SUBMIT", f"Version {a.current_version}")
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/start-review")
async def start_review(app_id: uuid.UUID, request: Request,
                       current_user: CurrentUser = Depends(require_permission("applications", "process")),
                       db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    await _move(db, request, current_user, a, "UNDER_REVIEW", "START_REVIEW")
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/request-documents")
async def request_documents(app_id: uuid.UUID, payload: Reason, request: Request,
                            current_user: CurrentUser = Depends(require_permission("applications", "process")),
                            db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    if a.status == "PENDING_CREDIT_ASSESSMENT" and not current_user.has_permission("assessments", "update"):
        raise conflict("INVALID_STATUS_TRANSITION", "Only the credit analyst can return a file under assessment",
                       "មានតែអ្នកវិភាគឥណទានអាចបង្វិលឯកសារវិញ")
    await _move(db, request, current_user, a, "PENDING_DOCUMENTS", "REQUEST_DOCUMENTS", payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/documents-provided")
async def documents_provided(app_id: uuid.UUID, payload: OptReason, request: Request,
                             current_user: CurrentUser = Depends(require_permission("applications", "update")),
                             db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    await _move(db, request, current_user, a, "UNDER_REVIEW", "DOCUMENTS_PROVIDED", payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/waive-document")
async def waive_document(app_id: uuid.UUID, payload: WaiveIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("applications", "approve")),
                         db: AsyncSession = Depends(get_db)):
    """BR-APP-002: a required document may be waived with approval and a reason."""
    a = await _load(db, app_id, current_user)
    if a.status not in ("SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS"):
        raise conflict("INVALID_STATUS_TRANSITION", "Documents can be waived only during review", "អាចលើកលែងឯកសារបានតែក្នុងការពិនិត្យ")
    if a.created_by == current_user.id:
        raise sod("You cannot waive documents on an application you created", "អ្នកមិនអាចលើកលែងឯកសារលើពាក្យដែលអ្នកបង្កើត")
    v = await _version(db, a.product_version_id)
    if payload.code not in (v.required_documents or []):
        raise unprocessable("ERR_VALIDATION_FAILED", f"{payload.code} is not a required document for this product",
                            "ឯកសារនេះមិនមែនជាឯកសារចាំបាច់")
    waivers = [w for w in (a.document_waivers or []) if w["code"] != payload.code]
    waivers.append({"code": payload.code, "reason": payload.reason, "waived_by": current_user.username, "waived_at": _now().isoformat()})
    a.document_waivers = waivers
    a.row_version += 1
    await _audit(db, request, current_user, "WAIVE_DOCUMENT", a.id, None, {"code": payload.code}, payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/complete-review")
async def complete_review(app_id: uuid.UUID, request: Request,
                          current_user: CurrentUser = Depends(require_permission("applications", "approve")),
                          db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    assert_transition(APPLICATION_TRANSITIONS, a.status, "PENDING_CREDIT_ASSESSMENT", "Application")
    v = await _version(db, a.product_version_id)
    missing = svc.missing_documents(await svc.document_checklist(db, a, v))
    if missing:  # AT-APP-02
        raise conflict("MISSING_REQUIRED_DOCUMENTS", f"Required documents missing: {', '.join(missing)}",
                       f"ខ្វះឯកសារចាំបាច់: {', '.join(missing)}", {"missing": missing})
    await _move(db, request, current_user, a, "PENDING_CREDIT_ASSESSMENT", "COMPLETE_REVIEW")
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/withdraw")
async def withdraw(app_id: uuid.UUID, payload: Reason, request: Request,
                   current_user: CurrentUser = Depends(require_permission("applications", "cancel")),
                   db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    await _release_links(db, a.id)
    await _move(db, request, current_user, a, "WITHDRAWN", "WITHDRAW", payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/resubmit")
async def resubmit(app_id: uuid.UUID, request: Request,
                   current_user: CurrentUser = Depends(require_permission("applications", "create")),
                   db: AsyncSession = Depends(get_db)):
    """FR-APP-010: a rejected application becomes an editable draft; the next submission is a new version."""
    a = await _load(db, app_id, current_user)
    v = await _version(db, a.product_version_id)
    if (v.eligibility or {}).get("allow_resubmission") is False:
        raise conflict("RESUBMISSION_NOT_PERMITTED", "This product does not allow resubmission", "ផលិតផលនេះមិនអនុញ្ញាតដាក់ឡើងវិញ")
    await _move(db, request, current_user, a, "DRAFT", "RESUBMIT")
    await db.commit()
    return ok(await _detail(db, a, current_user))


async def _release_links(db: AsyncSession, app_id: uuid.UUID) -> None:
    for l in (await db.execute(select(CollateralLink).where(CollateralLink.application_id == app_id,
                                                             CollateralLink.status == "PROPOSED"))).scalars().all():
        l.status = "RELEASED"
    for g in (await db.execute(select(GuaranteeLink).where(GuaranteeLink.application_id == app_id,
                                                            GuaranteeLink.status.in_(("PROPOSED", "APPROVED"))))).scalars().all():
        g.status = "RELEASED"
        g.release_reason = "Application closed"


@router.post("/loan-applications/{app_id}/comments", status_code=201)
async def add_comment(app_id: uuid.UUID, payload: CommentIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("applications", "view")),
                      db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    if payload.visibility == "CREDIT" and not (current_user.has_permission("assessments", "view") or current_user.has_permission("approvals", "view")):
        raise unprocessable("ERR_VALIDATION_FAILED", "Only credit staff can write credit-only comments", "មានតែបុគ្គលិកឥណទាន")
    a.comments.append(ApplicationComment(stage=a.status, visibility=payload.visibility, body=payload.body, created_by=current_user.id))
    a.last_activity_at = _now()
    await _audit(db, request, current_user, "COMMENT", a.id, None, {"stage": a.status, "visibility": payload.visibility})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/run-expiry")
async def run_expiry(request: Request, current_user: CurrentUser = Depends(require_permission("applications", "approve")),
                     db: AsyncSession = Depends(get_db)):
    """FR-APP-011: expire files idle in Pending Documents, and approvals not accepted within the validity period.
    Days come from settings extra.application_expiry (defaults 30 / 30). Intended for a daily scheduler."""
    s = await get_system_settings(db)
    cfg = (s.extra or {}).get("application_expiry", {})
    doc_days, acc_days = int(cfg.get("pending_documents_days", 30)), int(cfg.get("acceptance_days", 30))
    now = _now()
    expired = []
    rows = (await db.execute(select(LoanApplication).where(LoanApplication.status.in_(("PENDING_DOCUMENTS", "APPROVED")))
                             .options(selectinload(LoanApplication.history)))).scalars().all()
    for a in rows:
        last = a.last_activity_at or a.updated_at
        last = last if last.tzinfo else last.replace(tzinfo=timezone.utc)
        if a.status == "PENDING_DOCUMENTS" and now - last > timedelta(days=doc_days):
            await _move(db, request, current_user, a, "EXPIRED", "EXPIRE", f"No activity for {doc_days} days")
            await _release_links(db, a.id)
            expired.append(a.reference)
        elif a.status == "APPROVED" and a.loan_id:
            loan = (await db.execute(select(Loan).where(Loan.id == a.loan_id))).scalar_one_or_none()
            decided = a.decided_at if (a.decided_at and a.decided_at.tzinfo) else (a.decided_at or last).replace(tzinfo=timezone.utc)
            if loan and loan.status == "PENDING_ACCEPTANCE" and now - decided > timedelta(days=acc_days):
                await _move(db, request, current_user, a, "EXPIRED", "EXPIRE", f"Terms not accepted within {acc_days} days")
                await cancel_loan(db, request, current_user, loan, "Approval expired before acceptance")
                expired.append(a.reference)
    await db.commit()
    return ok({"expired": expired, "pending_documents_days": doc_days, "acceptance_days": acc_days})


async def cancel_loan(db, request, user, loan: Loan, reason: str) -> None:
    from app.models.origination import LOAN_TRANSITIONS

    prev = loan.status
    assert_transition(LOAN_TRANSITIONS, prev, "CANCELLED", "Loan")
    loan.status = "CANCELLED"
    loan.status_reason = reason
    db.add(LoanStatusHistory(loan_id=loan.id, from_status=prev, to_status="CANCELLED", reason=reason, created_by=user.id))
    for l in (await db.execute(select(CollateralLink).where(CollateralLink.loan_id == loan.id, CollateralLink.status == "PLEDGED"))).scalars().all():
        l.status = "RELEASED"
        asset = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == l.asset_id))).scalar_one()
        if asset.status in ("PLEDGED", "IN_CUSTODY"):
            asset.status = "ACCEPTED"
    for g in (await db.execute(select(GuaranteeLink).where(GuaranteeLink.loan_id == loan.id, GuaranteeLink.status == "ACTIVE"))).scalars().all():
        g.status = "RELEASED"
        g.release_reason = "Loan cancelled"
    await _audit(db, request, user, "CANCEL", loan.id, {"status": prev}, {"status": "CANCELLED"}, reason, entity="Loan")


# ----------------------------------------------------------------------------- credit assessment (CRA)
async def _metrics(db, a: LoanApplication, v: LoanProductVersion, income: Decimal, expenses: Decimal, existing: Decimal) -> tuple[dict, dict]:
    sched = await _schedule(db, a, v)
    proposed = svc.monthly_equivalent(sched, a.frequency, a.term)
    return svc.affordability(income, expenses, existing, proposed), sched


@router.put("/loan-applications/{app_id}/assessment")
async def save_assessment(app_id: uuid.UUID, payload: AssessmentIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("assessments", "update")),
                          db: AsyncSession = Depends(get_db)):
    """FR-CRA-001/002/004/005/006: create or update the analyst's draft assessment."""
    a = await _load(db, app_id, current_user)
    if a.status != "PENDING_CREDIT_ASSESSMENT":
        raise conflict("INVALID_STATUS_TRANSITION", "The application is not waiting for credit assessment",
                       "ពាក្យនេះមិនកំពុងរង់ចាំការវាយតម្លៃឥណទាន")
    if a.created_by == current_user.id:
        raise sod("The application creator cannot assess it", "អ្នកបង្កើតពាក្យមិនអាចវាយតម្លៃបានទេ")
    v = await _version(db, a.product_version_id)
    b = await _borrower(db, a.borrower_id)
    m, _ = await _metrics(db, a, v, payload.monthly_income, payload.monthly_expenses, payload.existing_installments)
    exc = await svc.detect_exceptions(db, a, v, b, dsr=m["dsr_pct"], capacity=m["capacity_pct"])
    draft = next((x for x in a.assessments if x.status == "DRAFT"), None)
    if draft is None:
        draft = CreditAssessment(version_no=len(a.assessments) + 1, application_version_no=a.current_version, status="DRAFT",
                                 currency=a.currency, created_by=current_user.id)
        a.assessments.append(draft)
    draft.application_version_no = a.current_version
    for k in ("monthly_income", "monthly_expenses", "existing_installments", "evidence", "risk_grade", "recommendation",
              "recommended_amount", "rationale"):
        setattr(draft, k, getattr(payload, k))
    draft.checklist = [c.model_dump() for c in payload.checklist]
    draft.proposed_conditions = [c.model_dump() for c in payload.proposed_conditions]
    draft.proposed_installment = m["proposed_installment"]
    draft.net_disposable_income = m["net_disposable_income"]
    draft.dsr_pct, draft.capacity_pct = m["dsr_pct"], m["capacity_pct"]
    draft.suggested_grade = svc.suggested_grade(m["dsr_pct"], m["capacity_pct"])
    draft.rule_version = f"{svc.RULE_SET}/product-v{v.version_no}"
    draft.rule_results = svc.rule_results(v, m, exc)
    await db.flush()
    await _audit(db, request, current_user, "SAVE_ASSESSMENT", a.id, None,
                 {"assessment_version": draft.version_no, "dsr_pct": draft.dsr_pct, "recommendation": draft.recommendation})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/assessment/submit")
async def submit_assessment(app_id: uuid.UUID, request: Request,
                            current_user: CurrentUser = Depends(require_permission("assessments", "process")),
                            db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    draft = next((x for x in a.assessments if x.status == "DRAFT"), None)
    if not draft:
        raise conflict("ASSESSMENT_MISSING", "Save the assessment before submitting it", "សូមរក្សាទុកការវាយតម្លៃជាមុនសិន")
    if a.created_by == current_user.id:
        raise sod("The application creator cannot assess it", "អ្នកបង្កើតពាក្យមិនអាចវាយតម្លៃបានទេ")
    missing = [f for f, val in (("risk_grade", draft.risk_grade), ("recommendation", draft.recommendation),
                                ("rationale", draft.rationale)) if not val]
    if missing:
        raise unprocessable("ERR_VALIDATION_FAILED", f"Complete before submitting: {', '.join(missing)}",
                            "សូមបំពេញមុនដាក់ស្នើ", [{"field": f, "code": "REQUIRED"} for f in missing])
    v = await _version(db, a.product_version_id)
    b = await _borrower(db, a.borrower_id)
    await _sync_exceptions(db, a, await svc.detect_exceptions(db, a, v, b, dsr=draft.dsr_pct, capacity=draft.capacity_pct))
    draft.status = "SUBMITTED"
    draft.submitted_by = current_user.id
    draft.submitted_at = _now()
    a.approval_level = 0
    a.required_role = svc.required_role(v, await svc.usd_equivalent(db, Decimal(a.amount), a.currency))
    await _move(db, request, current_user, a, "PENDING_APPROVAL", "SUBMIT_ASSESSMENT",
                f"{draft.recommendation.replace('_', ' ').capitalize()}; grade {draft.risk_grade}")
    await db.commit()
    return ok(await _detail(db, a, current_user))


# ----------------------------------------------------------------------------- approval (CRA)
async def _limit(db, user: CurrentUser, currency: str) -> Optional[Decimal]:
    """Own limit, or a higher one delegated for loan approval (FR-AUTH-006)."""
    from app.services.authority import limit_for
    return await limit_for(db, user, "LOAN_APPROVAL", currency)


def _sod_check(a: LoanApplication, user: CurrentUser) -> None:
    """FR-CRA-011 / BR-SEC-003 (AT-CRA-02)."""
    if a.created_by == user.id:
        raise sod("The application creator cannot decide it", "អ្នកបង្កើតពាក្យមិនអាចសម្រេចបានទេ")
    if any(x.submitted_by == user.id or x.created_by == user.id for x in a.assessments if x.status == "SUBMITTED"):
        raise sod("The credit analyst who assessed this application cannot decide it", "អ្នកវិភាគដែលបានវាយតម្លៃមិនអាចសម្រេចបានទេ")
    if any(d.created_by == user.id for d in _round_decisions(a)):
        raise sod("You already decided at an earlier level of this application", "អ្នកបានសម្រេចនៅកម្រិតមុនរួចហើយ")


@router.post("/loan-applications/{app_id}/decision")
async def decide(app_id: uuid.UUID, payload: DecisionIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("approvals", "view")),
                 db: AsyncSession = Depends(get_db)):
    """FR-CRA-007/008/012: approve, conditionally approve, reject or escalate within the approver's limit."""
    need = "reject" if payload.decision == "REJECT" else "approve"
    if not current_user.has_permission("approvals", need):
        from app.core.exceptions import forbidden

        raise forbidden(f"Missing permission 'approvals.{need}' for role {current_user.role_code}")
    a = await _load(db, app_id, current_user)
    if a.status != "PENDING_APPROVAL":
        raise conflict("INVALID_STATUS_TRANSITION", f"Application is {a.status}, not pending approval",
                       "ពាក្យនេះមិនកំពុងរង់ចាំការអនុម័ត")
    _sod_check(a, current_user)
    v = await _version(db, a.product_version_id)
    amount = payload.amount or a.approved_amount or a.amount
    term = payload.term or a.approved_term or a.term
    rate = payload.rate if payload.rate is not None else (a.approved_rate if a.approved_rate is not None else a.rate)
    countered = (payload.amount and payload.amount != a.amount) or (payload.term and payload.term != a.term) or \
                (payload.rate is not None and payload.rate != a.rate)
    if countered:
        if not payload.reason:
            raise unprocessable("ERR_VALIDATION_FAILED", "A reason is required when changing amount, term or rate",
                                "តម្រូវឱ្យមានមូលហេតុពេលប្តូរចំនួន រយៈពេល ឬអត្រា", [{"field": "reason", "code": "REQUIRED"}])
        probe = LoanApplication(amount=amount, currency=a.currency, term=term, frequency=a.frequency,
                                amortisation=a.amortisation, grace_type=a.grace_type, grace_periods=a.grace_periods)
        _raise_terms(_terms_errors(probe, v))
    if payload.decision == "REJECT" and not payload.reason:
        raise unprocessable("ERR_VALIDATION_FAILED", "A reason is required to reject", "តម្រូវឱ្យមានមូលហេតុដើម្បីបដិសេធ",
                            [{"field": "reason", "code": "REQUIRED"}])
    if payload.decision == "CONDITIONAL_APPROVE" and not payload.conditions:
        raise unprocessable("ERR_VALIDATION_FAILED", "Add at least one condition", "សូមបន្ថែមលក្ខខណ្ឌយ៉ាងហោចណាស់មួយ",
                            [{"field": "conditions", "code": "REQUIRED"}])
    sub = [x for x in a.assessments if x.status == "SUBMITTED"]
    limit = await _limit(db, current_user, a.currency)
    level = a.approval_level + 1
    if payload.decision == "REJECT":
        outcome = "REJECTED"
    elif payload.decision == "ESCALATE" or (limit is not None and Decimal(amount) > limit):
        outcome = "ESCALATED"  # AT-CRA-01
    else:
        outcome = "APPROVED"
    if outcome == "APPROVED":
        blocking = [e for e in a.exceptions if e.status != "APPROVED"]
        if blocking:  # BR-CRA-003
            raise conflict("EXCEPTION_NOT_APPROVED", "Policy exceptions must be approved before final approval: "
                           + ", ".join(e.code for e in blocking), "ការលើកលែងគោលការណ៍ត្រូវតែអនុម័តមុន",
                           {"exceptions": [e.code for e in blocking]})
    prev = a.status
    d = ApprovalDecision(level_no=level, decision=payload.decision, outcome=outcome, role_code=current_user.role_code,
                         approver_limit=limit, amount=Decimal(amount), currency=a.currency, term=term, rate=Decimal(rate),
                         reason=payload.reason, conditions=[c.model_dump() for c in payload.conditions], previous_status=prev,
                         application_version_no=a.current_version, created_at=_now(),
                         assessment_version_no=sub[-1].version_no if sub else None, created_by=current_user.id)
    a.decisions.append(d)
    a.approval_level = level
    a.approved_amount, a.approved_term, a.approved_rate = Decimal(amount), term, Decimal(rate)
    if outcome == "ESCALATED":
        await _move(db, request, current_user, a, "PENDING_APPROVAL", "ESCALATE",
                    payload.reason or f"Above approver limit {limit} {a.currency}; escalated to level {level + 1}")
    elif outcome == "REJECTED":
        a.decided_at = _now()
        await _release_links(db, a.id)
        await _move(db, request, current_user, a, "REJECTED", "REJECT", payload.reason)
    else:
        a.decided_at = _now()
        for dd in _round_decisions(a):
            for c in dd.conditions:
                a.conditions.append(ApplicationCondition(text=c["text"], stage=c["stage"], status="OPEN", created_by=current_user.id))
        await _move(db, request, current_user, a, "APPROVED", payload.decision, payload.reason)
        await _create_loan(db, request, current_user, a, v)
    await db.flush()
    await db.commit()
    return ok(await _detail(db, a, current_user))


async def _create_loan(db, request, user: CurrentUser, a: LoanApplication, v: LoanProductVersion) -> Loan:
    sched = await _schedule(db, a, v, amount=a.approved_amount, term=a.approved_term, rate=a.approved_rate)
    b = await _borrower(db, a.borrower_id)
    terms = {
        "application_reference": a.reference, "application_version_no": a.current_version,
        "product_version_id": str(v.id), "product_version_no": v.version_no, "customer_code": b.customer_code,
        "principal": str(a.approved_amount), "currency": a.currency, "term": a.approved_term, "rate": str(a.approved_rate),
        "rate_unit": v.rate_unit, "interest_method": v.interest_method, "amortisation": a.amortisation,
        "frequency": a.frequency, "day_count": v.day_count, "grace_type": a.grace_type, "grace_periods": a.grace_periods,
        "fees": v.fees, "penalty": v.penalty, "business_day_rule": v.business_day_rule,
    }
    loan = Loan(account_no=await next_document_number(db, "LOAN", "L", with_year=False), application_id=a.id,
                borrower_id=a.borrower_id, branch_id=a.branch_id, product_version_id=v.id, status="PENDING_ACCEPTANCE",
                principal=a.approved_amount, currency=a.currency, term=a.approved_term, rate=a.approved_rate,
                rate_unit=v.rate_unit, interest_method=v.interest_method, amortisation=a.amortisation,
                frequency=a.frequency, day_count=v.day_count, disbursement_date=a.expected_disbursement_date,
                first_due_date=a.first_due_date, terms_version=1, terms_snapshot=terms, schedule=sched, created_by=user.id)
    db.add(loan)
    await db.flush()
    db.add(LoanStatusHistory(loan_id=loan.id, from_status=None, to_status="PENDING_ACCEPTANCE", reason="Application approved",
                             created_by=user.id))
    a.loan_id = loan.id
    for l in (await db.execute(select(CollateralLink).where(CollateralLink.application_id == a.id, CollateralLink.status == "PROPOSED"))).scalars().all():
        l.loan_id = loan.id
        l.status = "PLEDGED"
        asset = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == l.asset_id))).scalar_one()
        if asset.status in ("REGISTERED", "UNDER_VERIFICATION", "ACCEPTED"):
            asset.status = "PLEDGED"
    for g in (await db.execute(select(GuaranteeLink).where(GuaranteeLink.application_id == a.id,
                                                            GuaranteeLink.status.in_(("PROPOSED", "APPROVED"))))).scalars().all():
        g.loan_id = loan.id
        g.status = "ACTIVE"
    await _audit(db, request, user, "CREATE", loan.id, None,
                 {"account_no": loan.account_no, "principal": loan.principal, "currency": loan.currency,
                  "application": a.reference}, entity="Loan")
    return loan


@router.get("/approvals/queue")
async def approval_queue(current_user: CurrentUser = Depends(require_permission("approvals", "view")),
                         db: AsyncSession = Depends(get_db)):
    """PG-08: applications waiting for a decision, with whether each is within the user's limit."""
    stmt = select(LoanApplication).where(LoanApplication.status == "PENDING_APPROVAL").options(
        selectinload(LoanApplication.assessments), selectinload(LoanApplication.decisions),
        selectinload(LoanApplication.exceptions)).order_by(LoanApplication.updated_at)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(LoanApplication.branch_id == scope)
    rows = (await db.execute(stmt)).scalars().all()
    lk = await _lookups(db, list(rows))
    out = []
    for a in rows:
        s = _summary(a, *lk)
        try:
            _sod_check(a, current_user)
            s["can_decide"] = True
        except AppException as e:
            s["can_decide"], s["blocked_reason"] = False, e.message
        limit = await _limit(db, current_user, a.currency)
        amt = a.approved_amount or a.amount
        s["within_limit"] = limit is None or Decimal(amt) <= limit
        sub = [x for x in a.assessments if x.status == "SUBMITTED"]
        s["recommendation"] = sub[-1].recommendation if sub else None
        s["dsr_pct"] = _dec(sub[-1].dsr_pct) if sub else None
        s["risk_grade"] = sub[-1].risk_grade if sub else None
        s["pending_exceptions"] = sum(1 for e in a.exceptions if e.status != "APPROVED")
        out.append(s)
    return ok(out, total=len(out))


# ----------------------------------------------------------------------------- policy exceptions (FR-CRA-010)
@router.get("/policy-exceptions")
async def list_exceptions(status: Optional[str] = "PENDING",
                          current_user: CurrentUser = Depends(require_permission("exceptions", "view")),
                          db: AsyncSession = Depends(get_db)):
    stmt = select(PolicyException, LoanApplication).join(LoanApplication, LoanApplication.id == PolicyException.application_id)
    if status:
        stmt = stmt.where(PolicyException.status == status)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(LoanApplication.branch_id == scope)
    rows = (await db.execute(stmt.order_by(PolicyException.created_at))).all()
    names = await _names(db)
    return ok([{"id": str(e.id), "application_id": str(a.id), "reference": a.reference, "application_status": a.status,
                "amount": str(a.amount), "currency": a.currency, "code": e.code, "message": e.message, "message_km": e.message_km,
                "status": e.status, "justification": e.justification, "decided_by": names.get(e.decided_by),
                "created_at": e.created_at.isoformat()} for e, a in rows])


@router.post("/loan-applications/{app_id}/exceptions/{exc_id}/justify")
async def justify_exception(app_id: uuid.UUID, exc_id: uuid.UUID, payload: Justify, request: Request,
                            current_user: CurrentUser = Depends(require_permission("applications", "view")),
                            db: AsyncSession = Depends(get_db)):
    if not (current_user.has_permission("applications", "update") or current_user.has_permission("assessments", "update")):
        from app.core.exceptions import forbidden

        raise forbidden("Missing permission to justify exceptions")
    a = await _load(db, app_id, current_user)
    e = next((x for x in a.exceptions if x.id == exc_id), None)
    if not e:
        raise not_found("Exception")
    e.justification = payload.justification
    await _audit(db, request, current_user, "JUSTIFY_EXCEPTION", a.id, None, {"code": e.code}, payload.justification)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/loan-applications/{app_id}/exceptions/{exc_id}/decide")
async def decide_exception(app_id: uuid.UUID, exc_id: uuid.UUID, payload: ExceptionDecision, request: Request,
                           current_user: CurrentUser = Depends(require_permission("exceptions", "view")),
                           db: AsyncSession = Depends(get_db)):
    need = "approve" if payload.approve else "reject"
    if not current_user.has_permission("exceptions", need):
        from app.core.exceptions import forbidden

        raise forbidden(f"Missing permission 'exceptions.{need}' for role {current_user.role_code}")
    a = await _load(db, app_id, current_user)
    e = next((x for x in a.exceptions if x.id == exc_id), None)
    if not e:
        raise not_found("Exception")
    if e.status != "PENDING":
        raise conflict("INVALID_STATUS_TRANSITION", "This exception was already decided", "ការលើកលែងនេះត្រូវបានសម្រេចរួចហើយ")
    if a.created_by == current_user.id:
        raise sod("The application creator cannot approve its exceptions", "អ្នកបង្កើតពាក្យមិនអាចអនុម័តការលើកលែងបានទេ")
    if payload.approve:  # FR-AUTH-006: exception approval limit by amount
        from app.services import authority
        await authority.check(db, current_user, "EXCEPTION", await svc.usd_equivalent(db, Decimal(a.amount), a.currency), "USD",
                              "The application amount")
    e.status = "APPROVED" if payload.approve else "REJECTED"
    e.decided_by, e.decided_at, e.decision_reason = current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "APPROVE_EXCEPTION" if payload.approve else "REJECT_EXCEPTION", a.id,
                 {"code": e.code, "status": "PENDING"}, {"code": e.code, "status": e.status}, payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


# ----------------------------------------------------------------------------- conditions (FR-CRA-009)
@router.post("/loan-applications/{app_id}/conditions/{cond_id}/fulfil")
async def fulfil_condition(app_id: uuid.UUID, cond_id: uuid.UUID, payload: FulfilIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("loans", "update")),
                           db: AsyncSession = Depends(get_db)):
    a = await _load(db, app_id, current_user)
    c = next((x for x in a.conditions if x.id == cond_id), None)
    if not c:
        raise not_found("Condition")
    if c.status != "OPEN":
        raise conflict("INVALID_STATUS_TRANSITION", "This condition is already closed", "លក្ខខណ្ឌនេះបានបិទរួចហើយ")
    if payload.waive and not current_user.has_permission("approvals", "approve"):
        from app.core.exceptions import forbidden

        raise forbidden("Waiving a condition needs approval authority")
    c.status = "WAIVED" if payload.waive else "FULFILLED"
    c.note, c.fulfilled_by, c.fulfilled_at = payload.note, current_user.id, _now()
    await _audit(db, request, current_user, "WAIVE_CONDITION" if payload.waive else "FULFIL_CONDITION", a.id, None,
                 {"condition": c.text, "stage": c.stage, "status": c.status}, payload.note)
    await db.commit()
    return ok(await _detail(db, a, current_user))
