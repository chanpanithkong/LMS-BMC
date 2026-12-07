"""Phase 8 API: provisioning (FR-ACC-008, RPT-38), recognition policy (FR-ACC-006, FR-PEN-009), bank reconciliation
(FR-ACC-010) and approval limits with delegation (FR-AUTH-006)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, get_client_ip, require_permission
from app.core.exceptions import conflict, forbidden, not_found, unprocessable
from app.models.accounting import AccountMapping, GLAccount, JournalEntry, JournalLine
from app.models.auth import Branch, User
from app.models.finance import (
    DEFAULT_CLASSES, DELEGATION_ACTIONS, POLICY_TRANSITIONS, ApprovalDelegation, BankMatch, BankStatement, BankStatementLine,
    ProvisionLine, ProvisionPolicy, ProvisionRun, RATE_VALUE_TRANSITIONS, RateIndex, RateIndexValue,
)
from app.models.ledger import LoanBalance
from app.models.products import LoanProductVersion
from app.schemas.common import ok
from app.services import bankrec
from app.services import provisioning as prov
from app.services import recognition as rec
from app.services.common import assert_not_self_approval, assert_transition, get_system_settings, next_document_number, record_audit_log
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import Line, post_journal, q2, reverse_journal

router = APIRouter(tags=["Finance controls"])
ZERO = Decimal("0.00")


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class NoteIn(BaseModel):
    comment: Optional[str] = Field(None, max_length=1000)


# ============================================================================ recognition policy (FR-ACC-006, FR-PEN-009)
class RecognitionIn(BaseModel):
    accrual_suspension_dpd: Optional[int] = Field(None, ge=1, le=3650)
    reverse_accrued_on_suspension: bool = True
    fee_recognition: dict[str, Literal["ON_CHARGE", "ON_COLLECTION", "DEFERRED"]] = Field(default_factory=dict)


async def _fee_codes(db) -> dict[str, str]:
    """Product fee codes (charged at disbursement) and the system's own charges."""
    out = {}
    for v in (await db.execute(select(LoanProductVersion))).scalars().all():
        for f in (v.fees or []) if isinstance(v.fees, list) else []:
            if isinstance(f, dict) and f.get("code"):
                out[str(f["code"]).upper()] = f.get("name_en") or f.get("name") or f["code"]
    return out


@router.get("/accounting/recognition-policy")
async def get_recognition(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    pol = await rec.policy(db)
    upfront = await _fee_codes(db)
    codes = [{"code": c, "name": n, "upfront": True} for c, n in sorted(upfront.items())] + \
            [{"code": c, "name": n, "upfront": False} for c, n in rec.SYSTEM_FEE_CODES.items() if c not in upfront]
    suspended = (await db.execute(select(func.count()).select_from(LoanBalance).where(LoanBalance.accrual_suspended.is_(True)))).scalar_one()
    return ok({**pol, "fee_codes": codes, "loans_suspended": suspended,
               "note": "Recognition settings are confirmed by the accountant (V-10). They change where income is posted, never what the borrower owes."})


@router.put("/accounting/recognition-policy")
async def put_recognition(payload: RecognitionIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("accounting", "update")), db: AsyncSession = Depends(get_db)):
    s = await get_system_settings(db)
    extra = dict(s.extra or {})
    old = rec.policy_from(extra)
    fees = {k.upper(): v for k, v in payload.fee_recognition.items()}
    upfront = await _fee_codes(db)
    bad = [k for k, v in fees.items() if v == "DEFERRED" and k not in upfront]
    if bad:
        raise unprocessable("VALIDATION_FAILED", f"Deferral applies to fees charged at disbursement only: {', '.join(bad)}",
                            "ការពន្យារអនុវត្តចំពោះកម្រៃពេលបញ្ចេញប្រាក់ប៉ុណ្ណោះ")
    extra["accounting"] = {**dict(extra.get("accounting") or {}), "accrual_suspension_dpd": payload.accrual_suspension_dpd,
                           "reverse_accrued_on_suspension": payload.reverse_accrued_on_suspension, "fee_recognition": fees}
    s.extra = extra
    new = rec.policy_from(extra)
    await _audit(db, request, current_user, "UPDATE_RECOGNITION_POLICY", "SystemSetting", s.id, old, new)
    await db.commit()
    return ok(new)


# ============================================================================ provisioning policy (FR-ACC-008)
class PolicyIn(BaseModel):
    effective_from: date
    base: Literal["PRINCIPAL", "PRINCIPAL_AND_INTEREST"] = "PRINCIPAL"
    classes: list[dict] = Field(..., min_length=1, max_length=12)
    restructured_min_class: Optional[str] = Field(None, max_length=30)
    note: Optional[str] = Field(None, max_length=2000)


def _pol(p: ProvisionPolicy, names: dict, user: CurrentUser) -> dict:
    acts = []
    if p.status == "DRAFT" and user.has_permission("accounting", "create"):
        acts += ["edit", "submit", "cancel"]
    if p.status == "PENDING_APPROVAL" and user.has_permission("accounting", "approve") and user.id not in (p.created_by, p.submitted_by):
        acts += ["approve", "reject"]
    if p.status == "PENDING_APPROVAL" and user.has_permission("accounting", "create"):
        acts.append("withdraw")
    return {"id": str(p.id), "version": p.version, "status": p.status, "effective_from": p.effective_from.isoformat(), "base": p.base,
            "classes": p.classes, "restructured_min_class": p.restructured_min_class, "note": p.note,
            "created_by": names.get(p.created_by), "submitted_by": names.get(p.submitted_by), "decided_by": names.get(p.decided_by),
            "decided_at": p.decided_at.isoformat() if p.decided_at else None, "decision_reason": p.decision_reason,
            "created_at": p.created_at.isoformat(), "actions": acts}


async def _policy(db, pid) -> ProvisionPolicy:
    p = (await db.execute(select(ProvisionPolicy).where(ProvisionPolicy.id == pid))).scalar_one_or_none()
    if not p:
        raise not_found("Provisioning policy")
    return p


@router.get("/accounting/provision-policies")
async def list_policies(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ProvisionPolicy).order_by(ProvisionPolicy.version.desc()))).scalars().all()
    names = await _names(db)
    try:
        in_force = (await prov.policy_for(db, date.today())).id
    except Exception:
        in_force = None
    return ok({"policies": [{**_pol(p, names, current_user), "in_force": p.id == in_force} for p in rows],
               "template": DEFAULT_CLASSES,
               "note": "The illustrative classes and rates must be replaced by the institution's approved methodology (V-09, V-10)."})


@router.post("/accounting/provision-policies", status_code=201)
async def create_policy(payload: PolicyIn, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "create")),
                        db: AsyncSession = Depends(get_db)):
    classes = prov.validate_classes(payload.classes, payload.base, payload.restructured_min_class)
    v = (await db.execute(select(func.max(ProvisionPolicy.version)))).scalar_one() or 0
    p = ProvisionPolicy(version=v + 1, status="DRAFT", effective_from=payload.effective_from, base=payload.base, classes=classes,
                        restructured_min_class=(payload.restructured_min_class or None) and payload.restructured_min_class.upper(),
                        note=payload.note, created_by=current_user.id)
    db.add(p)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "ProvisionPolicy", p.id, None, {"version": p.version, "classes": classes})
    await db.commit()
    return ok(_pol(p, await _names(db), current_user))


@router.patch("/accounting/provision-policies/{pid}")
async def update_policy(pid: uuid.UUID, payload: PolicyIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("accounting", "update")), db: AsyncSession = Depends(get_db)):
    p = await _policy(db, pid)
    if p.status != "DRAFT":
        raise conflict("INVALID_STATE", "Only a draft policy can be edited; create a new version instead", "មានតែសេចក្តីព្រាងទេដែលអាចកែបាន")
    old = {"classes": p.classes, "base": p.base, "effective_from": p.effective_from.isoformat()}
    p.classes = prov.validate_classes(payload.classes, payload.base, payload.restructured_min_class)
    p.base, p.effective_from, p.note = payload.base, payload.effective_from, payload.note
    p.restructured_min_class = payload.restructured_min_class.upper() if payload.restructured_min_class else None
    await _audit(db, request, current_user, "UPDATE", "ProvisionPolicy", p.id, old, {"classes": p.classes, "base": p.base})
    await db.commit()
    return ok(_pol(p, await _names(db), current_user))


async def _no_runs_after(db, d: date) -> None:
    last = await prov.latest_run(db)
    if last and d <= last.as_of:
        raise conflict("POLICY_NOT_PROSPECTIVE", f"Provision run {last.number} is posted for {last.as_of.isoformat()}; the policy must start after it",
                       "គោលការណ៍ត្រូវចាប់ផ្តើមក្រោយការគណនាចុងក្រោយ")


@router.post("/accounting/provision-policies/{pid}/{action}")
async def policy_action(pid: uuid.UUID, action: Literal["submit", "withdraw", "cancel", "approve", "reject"], payload: NoteIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    """Maker-checker: prepared and submitted by the accountant, approved by another user with accounting approval (Owner)."""
    need = "approve" if action in ("approve", "reject") else "create"
    if not current_user.has_permission("accounting", need):
        raise forbidden(f"Missing permission 'accounting.{need}'")
    p = await _policy(db, pid)
    before = p.status
    if action == "submit":
        assert_transition(POLICY_TRANSITIONS, p.status, "PENDING_APPROVAL", "Policy")
        await _no_runs_after(db, p.effective_from)
        p.status, p.submitted_by = "PENDING_APPROVAL", current_user.id
    elif action == "withdraw":
        assert_transition(POLICY_TRANSITIONS, p.status, "DRAFT", "Policy")
        p.status = "DRAFT"
    elif action == "cancel":
        assert_transition(POLICY_TRANSITIONS, p.status, "CANCELLED", "Policy")
        p.status = "CANCELLED"
    elif action == "approve":
        assert_transition(POLICY_TRANSITIONS, p.status, "ACTIVE", "Policy")
        assert_not_self_approval(p.created_by, current_user.id)
        assert_not_self_approval(p.submitted_by, current_user.id)
        await _no_runs_after(db, p.effective_from)
        for old in (await db.execute(select(ProvisionPolicy).where(ProvisionPolicy.status == "ACTIVE"))).scalars().all():
            old.status = "SUPERSEDED"
        p.status, p.decided_by, p.decided_at, p.decision_reason = "ACTIVE", current_user.id, _now(), payload.comment
    else:
        assert_transition(POLICY_TRANSITIONS, p.status, "REJECTED", "Policy")
        assert_not_self_approval(p.submitted_by, current_user.id)
        if not payload.comment or len(payload.comment.strip()) < 3:
            raise unprocessable("VALIDATION_FAILED", "Give a reason to reject", "សូមផ្តល់មូលហេតុ")
        p.status, p.decided_by, p.decided_at, p.decision_reason = "REJECTED", current_user.id, _now(), payload.comment
    await _audit(db, request, current_user, action.upper(), "ProvisionPolicy", p.id, {"status": before}, {"status": p.status}, payload.comment)
    await db.commit()
    return ok(_pol(p, await _names(db), current_user))


# ============================================================================ provision runs
class RunIn(BaseModel):
    as_of: date


def _run(r: ProvisionRun, names: dict, pol: Optional[ProvisionPolicy], branches: dict, lines: bool = False) -> dict:
    out = {"id": str(r.id), "number": r.number, "as_of": r.as_of.isoformat(), "status": r.status, "loans": r.loans,
           "policy_version": pol.version if pol else None,
           "totals": [{**t, "branch": branches.get(t.get("branch_id"), "-")} for t in (r.totals or [])],
           "created_by": names.get(r.created_by), "created_at": r.created_at.isoformat(),
           "reversed_by": names.get(r.reversed_by), "reversed_at": r.reversed_at.isoformat() if r.reversed_at else None,
           "reverse_reason": r.reverse_reason}
    if lines:
        out["lines"] = [{"loan_id": str(l.loan_id), "account_no": l.account_no, "branch": branches.get(str(l.branch_id), "-"),
                         "currency": l.currency, "dpd": l.dpd, "class_code": l.class_code, "restructured": l.restructured,
                         "base": str(l.base_amount), "rate_pct": str(l.rate_pct), "required": str(l.required)} for l in r.lines]
    return out


async def _branches(db) -> dict:
    return {str(b.id): b.code for b in (await db.execute(select(Branch))).scalars().all()}


@router.get("/accounting/provision-preview")
async def provision_preview(as_of: Optional[date] = None, current_user: CurrentUser = Depends(require_permission("accounting", "view")),
                            db: AsyncSession = Depends(get_db)):
    d = min(as_of or date.today(), date.today())
    pol = await prov.policy_for(db, d)
    rows = await prov.compute(db, pol, d)
    by: dict = {}
    for x in rows:
        k = (x["currency"], x["class"]["code"])
        g = by.setdefault(k, {"currency": x["currency"], "class_code": x["class"]["code"], "label_en": x["class"]["label_en"],
                              "label_km": x["class"]["label_km"], "rate_pct": x["class"]["rate_pct"], "loans": 0, "base": ZERO, "required": ZERO})
        g["loans"] += 1
        g["base"] += x["base"]
        g["required"] += x["required"]
    order = {c["code"]: i for i, c in enumerate(pol.classes)}
    summary = sorted(by.values(), key=lambda g: (g["currency"], order.get(g["class_code"], 99)))
    held = {}
    for cur in ("USD", "KHR"):
        tot = ZERO
        brs = {x["loan"].branch_id for x in rows if x["currency"] == cur}
        for br in brs:
            tot += (await prov.allowance_balance(db, cur, br))[1]
        held[cur] = str(q2(tot))
    return ok({"as_of": d.isoformat(), "policy_version": pol.version, "base": pol.base,
               "summary": [{**g, "base": str(q2(g["base"])), "required": str(q2(g["required"]))} for g in summary],
               "allowance_held": held})


@router.get("/accounting/provision-runs")
async def list_runs(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    runs = (await db.execute(select(ProvisionRun).order_by(ProvisionRun.as_of.desc(), ProvisionRun.created_at.desc()).limit(200))).scalars().all()
    pols = {p.id: p for p in (await db.execute(select(ProvisionPolicy))).scalars().all()}
    names, brs = await _names(db), await _branches(db)
    last = await prov.latest_run(db)
    return ok([{**_run(r, names, pols.get(r.policy_id), brs),
                "can_reverse": r.status == "POSTED" and last is not None and r.id == last.id and current_user.has_permission("accounting", "process")}
               for r in runs])


@router.get("/accounting/provision-runs/{rid}")
async def get_run(rid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    r = (await db.execute(select(ProvisionRun).where(ProvisionRun.id == rid).options(selectinload(ProvisionRun.lines)))).scalar_one_or_none()
    if not r:
        raise not_found("Provision run")
    pol = (await db.execute(select(ProvisionPolicy).where(ProvisionPolicy.id == r.policy_id))).scalar_one_or_none()
    return ok(_run(r, await _names(db), pol, await _branches(db), lines=True))


@router.post("/accounting/provision-runs", status_code=201)
async def create_run(payload: RunIn, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "process")),
                     db: AsyncSession = Depends(get_db)):
    body = payload.model_dump(mode="json")
    stored = await idem_lookup(db, request, current_user, "provision.run", body)
    if stored is not None:
        return stored
    r = await prov.run(db, current_user.id, payload.as_of)
    await _audit(db, request, current_user, "RUN_PROVISION", "ProvisionRun", r.id, None,
                 {"number": r.number, "as_of": r.as_of.isoformat(), "totals": r.totals})
    pol = (await db.execute(select(ProvisionPolicy).where(ProvisionPolicy.id == r.policy_id))).scalar_one()
    resp = ok(_run(r, await _names(db), pol, await _branches(db)))
    await idem_save(db, request, current_user, "provision.run", body, resp)
    await db.commit()
    return resp


@router.post("/accounting/provision-runs/{rid}/reverse")
async def reverse_run(rid: uuid.UUID, payload: ReasonIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("accounting", "process")), db: AsyncSession = Depends(get_db)):
    r = (await db.execute(select(ProvisionRun).where(ProvisionRun.id == rid))).scalar_one_or_none()
    if not r:
        raise not_found("Provision run")
    last = await prov.latest_run(db)
    if r.status != "POSTED" or not last or last.id != r.id:
        raise conflict("INVALID_STATE", "Only the latest posted run can be reversed", "មានតែការគណនាចុងក្រោយទេដែលអាចបង្វិលបាន")
    for jid in r.journal_ids or []:
        await reverse_journal(db, uuid.UUID(jid), user_id=current_user.id, reason=f"Provision run {r.number} reversed: {payload.reason}",
                              value_date=date.today())
    r.status, r.reversed_by, r.reversed_at, r.reverse_reason = "REVERSED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REVERSE", "ProvisionRun", r.id, {"status": "POSTED"}, {"status": "REVERSED"}, payload.reason)
    await db.commit()
    return ok({"id": str(r.id), "status": r.status})


# ============================================================================ bank reconciliation (FR-ACC-010)
class StatementIn(BaseModel):
    account_code: str = Field(..., max_length=20)
    currency: Literal["USD", "KHR"]
    statement_ref: Optional[str] = Field(None, max_length=80)
    period_from: date
    period_to: date
    opening_balance: Decimal
    closing_balance: Decimal
    file_name: Optional[str] = Field(None, max_length=200)
    csv: str = Field(..., min_length=10, max_length=2_000_000)


class MatchIn(BaseModel):
    journal_line_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=50)


class AdjustIn(BaseModel):
    account_code: str = Field(..., max_length=20)
    description: str = Field(..., min_length=3, max_length=300)


async def _statement(db, sid) -> BankStatement:
    st = (await db.execute(select(BankStatement).where(BankStatement.id == sid).options(selectinload(BankStatement.lines)))).scalar_one_or_none()
    if not st:
        raise not_found("Bank statement")
    return st


async def _line(db, lid) -> tuple[BankStatement, BankStatementLine]:
    l = (await db.execute(select(BankStatementLine).where(BankStatementLine.id == lid))).scalar_one_or_none()
    if not l:
        raise not_found("Statement line")
    st = await _statement(db, l.statement_id)
    if st.status != "OPEN":
        raise conflict("INVALID_STATE", "The statement is already reconciled", "របាយការណ៍នេះបានផ្ទៀងផ្ទាត់រួច")
    return st, next(x for x in st.lines if x.id == l.id)


def _st(st: BankStatement, names: dict, accts: dict, summary: Optional[dict] = None) -> dict:
    return {"id": str(st.id), "number": st.number, "account_code": st.account_code, "account_name": accts.get(st.account_code, ""),
            "currency": st.currency, "statement_ref": st.statement_ref, "period_from": st.period_from.isoformat(),
            "period_to": st.period_to.isoformat(), "opening_balance": str(st.opening_balance), "closing_balance": str(st.closing_balance),
            "status": st.status, "file_name": st.file_name, "imported_by": names.get(st.created_by), "created_at": st.created_at.isoformat(),
            "reconciled_by": names.get(st.reconciled_by), "reconciled_at": st.reconciled_at.isoformat() if st.reconciled_at else None,
            "summary": summary if summary is not None else (st.summary or {})}


async def _accts(db) -> dict:
    return {a.code: a.name_en for a in (await db.execute(select(GLAccount))).scalars().all()}


@router.get("/accounting/bank-accounts")
async def bank_accounts(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    codes = set((await db.execute(select(AccountMapping.account_code).where(AccountMapping.key.in_(("BANK_TRANSFER", "WALLET"))))).scalars().all())
    rows = (await db.execute(select(GLAccount).where(GLAccount.account_type == "ASSET", GLAccount.postable.is_(True),
                                                     GLAccount.is_active.is_(True)).order_by(GLAccount.code))).scalars().all()
    return ok([{"code": a.code, "name_en": a.name_en, "name_km": a.name_km, "currency": a.currency, "mapped_bank": a.code in codes}
               for a in rows if a.code in codes or a.code.startswith("10")])


@router.get("/accounting/bank-statements")
async def list_statements(account_code: Optional[str] = None, status: Optional[str] = None,
                          current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(BankStatement).options(selectinload(BankStatement.lines))
    if account_code:
        stmt = stmt.where(BankStatement.account_code == account_code)
    if status:
        stmt = stmt.where(BankStatement.status == status)
    rows = (await db.execute(stmt.order_by(BankStatement.period_to.desc()).limit(200))).scalars().all()
    names, accts = await _names(db), await _accts(db)
    out = []
    for st in rows:
        sm = st.summary if st.status == "RECONCILED" else {"matched": sum(1 for l in st.lines if l.status in bankrec.CLEARED), "lines": len(st.lines)}
        out.append(_st(st, names, accts, sm))
    return ok(out)


@router.post("/accounting/bank-statements", status_code=201)
async def import_statement(payload: StatementIn, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "create")),
                           db: AsyncSession = Depends(get_db)):
    body = payload.model_dump(mode="json")
    stored = await idem_lookup(db, request, current_user, "bankstatement.import", body)
    if stored is not None:
        return stored
    lines = bankrec.parse_csv(payload.csv)
    opening, closing = q2(payload.opening_balance), q2(payload.closing_balance)
    await bankrec.validate_new(db, payload.account_code, payload.currency, payload.period_from, payload.period_to, opening, closing, lines)
    st = BankStatement(number=await next_document_number(db, "BANK_STATEMENT", "BST"), account_code=payload.account_code,
                       currency=payload.currency, statement_ref=payload.statement_ref, period_from=payload.period_from,
                       period_to=payload.period_to, opening_balance=opening, closing_balance=closing, status="OPEN",
                       file_name=payload.file_name, created_by=current_user.id, summary={},
                       lines=[BankStatementLine(line_no=i + 1, txn_date=l["txn_date"], description=l["description"], reference=l["reference"],
                                                amount=l["amount"], status="UNMATCHED") for i, l in enumerate(lines)])
    db.add(st)
    await db.flush()
    matched = await bankrec.auto_match(db, st, current_user.id)
    await _audit(db, request, current_user, "IMPORT", "BankStatement", st.id, None,
                 {"number": st.number, "account": st.account_code, "lines": len(lines), "auto_matched": matched})
    resp = ok({**_st(st, await _names(db), await _accts(db), await bankrec.summary(db, st)), "auto_matched": matched})
    await idem_save(db, request, current_user, "bankstatement.import", body, resp)
    await db.commit()
    return resp


async def _line_out(db, st: BankStatement) -> list[dict]:
    ids = [l.id for l in st.lines]
    matches = (await db.execute(select(BankMatch, JournalLine, JournalEntry).join(JournalLine, JournalLine.id == BankMatch.journal_line_id)
                                .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                                .where(BankMatch.statement_line_id.in_(ids or [uuid.UUID(int=0)])))).all()
    by: dict = {}
    for m, jl, je in matches:
        by.setdefault(m.statement_line_id, []).append({"journal_line_id": str(jl.id), "journal_id": str(je.id), "journal": je.number,
                                                        "date": je.value_date.isoformat(), "description": je.description,
                                                        "amount": str(q2(jl.debit - jl.credit))})
    adj = {}
    for l in st.lines:
        if l.adjustment_journal_id:
            j = (await db.execute(select(JournalEntry).where(JournalEntry.id == l.adjustment_journal_id))).scalar_one_or_none()
            adj[l.id] = {"id": str(j.id), "number": j.number, "status": j.status} if j else None
    return [{"id": str(l.id), "line_no": l.line_no, "txn_date": l.txn_date.isoformat(), "description": l.description, "reference": l.reference,
             "amount": str(l.amount), "status": l.status, "match_method": l.match_method, "note": l.note,
             "matches": by.get(l.id, []), "adjustment": adj.get(l.id)} for l in st.lines]


@router.get("/accounting/bank-statements/{sid}")
async def get_statement(sid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("accounting", "view")),
                        db: AsyncSession = Depends(get_db)):
    st = await _statement(db, sid)
    if st.status == "OPEN":
        await bankrec.refresh_adjustments(db, st)
        await db.commit()
        st = await _statement(db, sid)
    sm = await bankrec.summary(db, st) if st.status == "OPEN" else st.summary
    return ok({**_st(st, await _names(db), await _accts(db), sm), "lines": await _line_out(db, st),
               "can_edit": st.status == "OPEN" and current_user.has_permission("accounting", "process")})


@router.get("/accounting/bank-statements/{sid}/candidates")
async def candidates(sid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("accounting", "view")),
                     db: AsyncSession = Depends(get_db)):
    """Ledger lines on the bank account not yet cleared, from 31 days before the period to 31 days after."""
    st = await _statement(db, sid)
    rows = await bankrec.gl_lines(db, st, st.period_from - timedelta(days=31), st.period_to + timedelta(days=31))
    return ok([{"journal_line_id": str(jl.id), "journal_id": str(je.id), "journal": je.number, "date": je.value_date.isoformat(),
                "entry_date": je.entry_date.isoformat(), "description": je.description, "source_type": je.source_type,
                "amount": str(q2(jl.debit - jl.credit))} for jl, je in rows])


@router.post("/accounting/bank-statements/{sid}/auto-match")
async def run_auto_match(sid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "process")),
                         db: AsyncSession = Depends(get_db)):
    st = await _statement(db, sid)
    if st.status != "OPEN":
        raise conflict("INVALID_STATE", "The statement is already reconciled", "របាយការណ៍នេះបានផ្ទៀងផ្ទាត់រួច")
    n = await bankrec.auto_match(db, st, current_user.id)
    await _audit(db, request, current_user, "AUTO_MATCH", "BankStatement", st.id, None, {"matched": n})
    await db.commit()
    return ok({"matched": n})


@router.post("/accounting/bank-statement-lines/{lid}/match")
async def match_line(lid: uuid.UUID, payload: MatchIn, request: Request,
                     current_user: CurrentUser = Depends(require_permission("accounting", "process")), db: AsyncSession = Depends(get_db)):
    st, l = await _line(db, lid)
    await bankrec.manual_match(db, st, l, payload.journal_line_ids, current_user.id)
    await _audit(db, request, current_user, "MATCH", "BankStatementLine", l.id, {"status": "UNMATCHED"},
                 {"status": "MATCHED", "journal_lines": [str(x) for x in payload.journal_line_ids]})
    await db.commit()
    return ok({"id": str(l.id), "status": l.status})


@router.post("/accounting/bank-statement-lines/{lid}/unmatch")
async def unmatch_line(lid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "process")),
                       db: AsyncSession = Depends(get_db)):
    st, l = await _line(db, lid)
    await bankrec.unmatch(db, l)
    await _audit(db, request, current_user, "UNMATCH", "BankStatementLine", l.id, {"status": "MATCHED"}, {"status": "UNMATCHED"})
    await db.commit()
    return ok({"id": str(l.id), "status": l.status})


@router.post("/accounting/bank-statement-lines/{lid}/adjustment", status_code=201)
async def adjust_line(lid: uuid.UUID, payload: AdjustIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("accounting", "create")), db: AsyncSession = Depends(get_db)):
    """An item only the bank recorded (charges, interest): a manual journal that needs approval by another user (FR-ACC-009)."""
    st, l = await _line(db, lid)
    if l.status != "UNMATCHED":
        raise conflict("INVALID_STATE", "Only an open line can get an adjustment", "មានតែជួរបើកចំហទេ")
    if payload.account_code == st.account_code:
        raise unprocessable("VALIDATION_FAILED", "Choose the other side of the entry, not the bank account itself", "សូមជ្រើសគណនីផ្ទុយ")
    amt = q2(abs(l.amount))
    lines = [Line(code=st.account_code, debit=amt), Line(code=payload.account_code, credit=amt)] if l.amount > 0 else \
        [Line(code=payload.account_code, debit=amt), Line(code=st.account_code, credit=amt)]
    j = await post_journal(db, user_id=current_user.id, value_date=l.txn_date, currency=st.currency, source_type="BANK_ADJUSTMENT",
                           source_id=l.id, description=f"{st.number} line {l.line_no}: {payload.description}", lines=lines, manual=True,
                           status="PENDING_APPROVAL")
    l.status, l.adjustment_journal_id, l.note = "ADJUSTMENT_PENDING", j.id, payload.description[:300]
    await _audit(db, request, current_user, "BANK_ADJUSTMENT", "BankStatementLine", l.id, {"status": "UNMATCHED"},
                 {"status": "ADJUSTMENT_PENDING", "journal": j.number})
    await db.commit()
    return ok({"id": str(l.id), "status": l.status, "journal": j.number})


@router.post("/accounting/bank-statements/{sid}/complete")
async def complete_statement(sid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "process")),
                             db: AsyncSession = Depends(get_db)):
    st = await _statement(db, sid)
    if st.status != "OPEN":
        raise conflict("INVALID_STATE", "The statement is already reconciled", "របាយការណ៍នេះបានផ្ទៀងផ្ទាត់រួច")
    await bankrec.refresh_adjustments(db, st)
    sm = await bankrec.summary(db, st)
    if not sm["can_complete"]:
        raise conflict("RECONCILIATION_INCOMPLETE",
                       f"{sm['open_statement_lines']} line(s) are not cleared and the difference is {sm['difference']}",
                       "នៅមានជួរមិនទាន់ផ្គូផ្គង ឬមានភាពខុសគ្នា")
    st.status, st.reconciled_by, st.reconciled_at, st.summary = "RECONCILED", current_user.id, _now(), sm
    await _audit(db, request, current_user, "RECONCILE", "BankStatement", st.id, {"status": "OPEN"}, {"status": "RECONCILED", **sm})
    await db.commit()
    return ok({"id": str(st.id), "status": st.status, "summary": sm})


@router.post("/accounting/bank-statements/{sid}/discard")
async def discard_statement(sid: uuid.UUID, payload: ReasonIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("accounting", "create")), db: AsyncSession = Depends(get_db)):
    """A wrong import is removed while nothing on it is cleared or waiting for an adjustment."""
    st = await _statement(db, sid)
    if st.status != "OPEN" or any(l.status != "UNMATCHED" for l in st.lines):
        raise conflict("INVALID_STATE", "Unmatch the lines first; reconciled statements are kept", "សូមដកការផ្គូផ្គងជាមុនសិន")
    await _audit(db, request, current_user, "DISCARD", "BankStatement", st.id, {"number": st.number, "lines": len(st.lines)}, None, payload.reason)
    await db.delete(st)
    await db.commit()
    return ok({"discarded": True})


# ============================================================================ approval limits and delegation (FR-AUTH-006)
class LimitsIn(BaseModel):
    approval_limit_usd: Decimal = Field(..., ge=0)
    approval_limit_khr: Decimal = Field(..., ge=0)
    action_limits: dict[Literal["EXCEPTION", "WAIVER", "WRITE_OFF", "REVERSAL", "RESTRUCTURE"], Optional[Decimal]] = Field(default_factory=dict)


class DelegationIn(BaseModel):
    from_user_id: uuid.UUID
    to_user_id: uuid.UUID
    actions: list[Literal["LOAN_APPROVAL", "EXCEPTION", "WAIVER", "WRITE_OFF", "REVERSAL", "RESTRUCTURE"]] = Field(..., min_length=1)
    starts_on: date
    ends_on: date
    reason: str = Field(..., min_length=3, max_length=1000)


MAX_DELEGATION_DAYS = 90


def _limits(u: User) -> dict:
    return {"user_id": str(u.id), "username": u.username, "full_name_en": u.full_name_en, "role": u.role.code if u.role else None,
            "is_active": u.is_active, "approval_limit_usd": str(u.approval_limit_usd), "approval_limit_khr": str(u.approval_limit_khr),
            "action_limits": {k: (str(v) if v is not None else None) for k, v in (u.action_limits or {}).items()}}


@router.get("/approval-limits")
async def list_limits(current_user: CurrentUser = Depends(require_permission("users", "view")), db: AsyncSession = Depends(get_db)):
    users = (await db.execute(select(User).options(selectinload(User.role)).order_by(User.username))).scalars().all()
    return ok({"users": [_limits(u) for u in users], "actions": list(DELEGATION_ACTIONS),
               "can_edit": current_user.has_permission("users", "approve")})


@router.put("/approval-limits/{user_id}")
async def set_limits(user_id: uuid.UUID, payload: LimitsIn, request: Request,
                     current_user: CurrentUser = Depends(require_permission("users", "approve")), db: AsyncSession = Depends(get_db)):
    """Owner sets limits; nobody changes their own (BR-SEC-003)."""
    u = (await db.execute(select(User).where(User.id == user_id).options(selectinload(User.role)))).scalar_one_or_none()
    if not u:
        raise not_found("User")
    if u.id == current_user.id:
        raise forbidden("You cannot change your own approval limits")
    old = _limits(u)
    u.approval_limit_usd, u.approval_limit_khr = q2(payload.approval_limit_usd), q2(payload.approval_limit_khr)
    u.action_limits = {k: str(q2(v)) for k, v in payload.action_limits.items() if v is not None}
    await _audit(db, request, current_user, "SET_APPROVAL_LIMITS", "User", u.id, old, _limits(u))
    await db.commit()
    return ok(_limits(u))


def _dl(d: ApprovalDelegation, users: dict, current_user: CurrentUser) -> dict:
    today = date.today()
    state = d.status if d.status != "ACTIVE" else ("SCHEDULED" if d.starts_on > today else "EXPIRED" if d.ends_on < today else "ACTIVE")
    fu, tu = users.get(d.from_user_id), users.get(d.to_user_id)
    return {"id": str(d.id), "from_user_id": str(d.from_user_id), "from_user": fu.username if fu else None,
            "to_user_id": str(d.to_user_id), "to_user": tu.username if tu else None, "actions": d.actions,
            "starts_on": d.starts_on.isoformat(), "ends_on": d.ends_on.isoformat(), "reason": d.reason, "status": state,
            "created_by": users[d.created_by].username if d.created_by in users else None, "created_at": d.created_at.isoformat(),
            "revoked_by": users[d.revoked_by].username if d.revoked_by in users else None,
            "can_revoke": state in ("ACTIVE", "SCHEDULED") and current_user.has_permission("users", "approve")}


@router.get("/approval-delegations")
async def list_delegations(current_user: CurrentUser = Depends(require_permission("users", "view")), db: AsyncSession = Depends(get_db)):
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    rows = (await db.execute(select(ApprovalDelegation).order_by(ApprovalDelegation.starts_on.desc()).limit(300))).scalars().all()
    return ok([_dl(d, users, current_user) for d in rows])


@router.post("/approval-delegations", status_code=201)
async def create_delegation(payload: DelegationIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("users", "approve")), db: AsyncSession = Depends(get_db)):
    if payload.from_user_id == payload.to_user_id:
        raise unprocessable("VALIDATION_FAILED", "Choose two different users", "សូមជ្រើសអ្នកប្រើពីរនាក់ផ្សេងគ្នា")
    if payload.ends_on < payload.starts_on or payload.ends_on < date.today():
        raise unprocessable("VALIDATION_FAILED", "The delegation must end on or after it starts, and not in the past", "កាលបរិច្ឆេទមិនត្រឹមត្រូវ")
    if (payload.ends_on - payload.starts_on).days > MAX_DELEGATION_DAYS:
        raise unprocessable("VALIDATION_FAILED", f"A delegation lasts at most {MAX_DELEGATION_DAYS} days", f"ការផ្ទេរសិទ្ធិមិនលើស {MAX_DELEGATION_DAYS} ថ្ងៃ")
    if current_user.id == payload.to_user_id:
        raise forbidden("You cannot delegate limits to yourself")
    users = {u.id: u for u in (await db.execute(select(User).where(User.id.in_((payload.from_user_id, payload.to_user_id))))).scalars().all()}
    if len(users) != 2 or not all(u.is_active for u in users.values()):
        raise unprocessable("VALIDATION_FAILED", "Both users must exist and be active", "អ្នកប្រើទាំងពីរត្រូវតែសកម្ម")
    d = ApprovalDelegation(from_user_id=payload.from_user_id, to_user_id=payload.to_user_id, actions=sorted(set(payload.actions)),
                           starts_on=payload.starts_on, ends_on=payload.ends_on, reason=payload.reason, status="ACTIVE",
                           created_by=current_user.id)
    db.add(d)
    await db.flush()
    await _audit(db, request, current_user, "DELEGATE", "ApprovalDelegation", d.id, None,
                 {"from": users[payload.from_user_id].username, "to": users[payload.to_user_id].username, "actions": d.actions,
                  "starts_on": d.starts_on.isoformat(), "ends_on": d.ends_on.isoformat()}, payload.reason)
    await db.commit()
    all_users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    return ok(_dl(d, all_users, current_user))


@router.post("/approval-delegations/{did}/revoke")
async def revoke_delegation(did: uuid.UUID, payload: ReasonIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("users", "approve")), db: AsyncSession = Depends(get_db)):
    d = (await db.execute(select(ApprovalDelegation).where(ApprovalDelegation.id == did))).scalar_one_or_none()
    if not d:
        raise not_found("Delegation")
    if d.status != "ACTIVE" or d.ends_on < date.today():
        raise conflict("INVALID_STATE", "The delegation has already ended", "ការផ្ទេរសិទ្ធិបានបញ្ចប់រួច")
    d.status, d.revoked_by, d.revoked_at = "REVOKED", current_user.id, _now()
    await _audit(db, request, current_user, "REVOKE", "ApprovalDelegation", d.id, {"status": "ACTIVE"}, {"status": "REVOKED"}, payload.reason)
    await db.commit()
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    return ok(_dl(d, users, current_user))


# ============================================================================ variable-rate indexes (phase 9, FR-CALC-013)
class RateIndexIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=40, pattern=r"^[A-Z0-9_-]+$")
    name_en: str = Field(..., min_length=2, max_length=160)
    name_km: Optional[str] = Field(None, max_length=160)
    currency: Optional[Literal["USD", "KHR"]] = None


class RateValueIn(BaseModel):
    effective_from: date
    value_pct: Decimal = Field(..., ge=0, le=100, max_digits=9, decimal_places=4)
    note: Optional[str] = Field(None, max_length=1000)


def _rv(v: RateIndexValue, names: dict, current_user: CurrentUser) -> dict:
    return {"id": str(v.id), "effective_from": v.effective_from.isoformat(), "value_pct": str(v.value_pct), "note": v.note,
            "status": v.status, "created_by": names.get(v.created_by), "created_at": v.created_at.isoformat(),
            "decided_by": names.get(v.decided_by), "decided_at": v.decided_at.isoformat() if v.decided_at else None,
            "decision_note": v.decision_note, "applied_at": v.applied_at.isoformat() if v.applied_at else None,
            "applied_summary": v.applied_summary,
            "can_decide": v.status == "PENDING_APPROVAL" and current_user.has_permission("accounting", "approve")
            and v.created_by != current_user.id}


async def _ri(db, idx: RateIndex, names: dict, current_user: CurrentUser) -> dict:
    from app.services import repricing
    loans = await repricing.loans_on(db, idx.code, idx.currency)
    products = (await db.execute(select(func.count(func.distinct(LoanProductVersion.product_id)))
                                 .where(LoanProductVersion.rate_type == "VARIABLE", LoanProductVersion.rate_index == idx.code))).scalar_one()
    current = next((v for v in idx.values if v.status in ("APPROVED", "APPLIED") and v.effective_from <= date.today()), None)
    return {"id": str(idx.id), "code": idx.code, "name_en": idx.name_en, "name_km": idx.name_km, "currency": idx.currency,
            "is_active": idx.is_active, "current_value": str(current.value_pct) if current else None,
            "current_from": current.effective_from.isoformat() if current else None, "active_loans": len(loans),
            "products": products, "values": [_rv(v, names, current_user) for v in idx.values]}


async def _index(db, iid: uuid.UUID) -> RateIndex:
    idx = (await db.execute(select(RateIndex).where(RateIndex.id == iid).options(selectinload(RateIndex.values))
                            .execution_options(populate_existing=True))).scalar_one_or_none()
    if not idx:
        raise not_found("Rate index")
    return idx


@router.get("/rate-indexes")
async def list_rate_indexes(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    names = await _names(db)
    rows = (await db.execute(select(RateIndex).options(selectinload(RateIndex.values)).order_by(RateIndex.code))).scalars().all()
    return ok({"indexes": [await _ri(db, i, names, current_user) for i in rows],
               "can_create": current_user.has_permission("accounting", "create")})


@router.post("/rate-indexes", status_code=201)
async def create_rate_index(payload: RateIndexIn, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "create")),
                            db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(RateIndex.id).where(RateIndex.code == payload.code))).first():
        raise conflict("DUPLICATE_CODE", f"Index {payload.code} already exists", "សន្ទស្សន៍នេះមានរួចហើយ")
    idx = RateIndex(code=payload.code, name_en=payload.name_en, name_km=payload.name_km, currency=payload.currency, is_active=True,
                    created_by=current_user.id, values=[])
    db.add(idx)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "RateIndex", idx.id, None, payload.model_dump(mode="json"))
    await db.commit()
    return ok(await _ri(db, await _index(db, idx.id), await _names(db), current_user))


@router.post("/rate-indexes/{iid}/values", status_code=201)
async def propose_rate_value(iid: uuid.UUID, payload: RateValueIn, request: Request,
                             current_user: CurrentUser = Depends(require_permission("accounting", "create")), db: AsyncSession = Depends(get_db)):
    """A new index value; it takes effect after another user approves it. Prospective only (BR-CALC-006)."""
    idx = await _index(db, iid)
    if payload.effective_from < date.today():
        raise unprocessable("RATE_CHANGE_NOT_PROSPECTIVE", "An index value applies from today or a later date",
                            "តម្លៃសន្ទស្សន៍អនុវត្តចាប់ពីថ្ងៃនេះ ឬក្រោយ")
    if any(v.effective_from == payload.effective_from and v.status != "REJECTED" for v in idx.values):
        raise conflict("DUPLICATE_DATE", "The index already has a value from this date", "សន្ទស្សន៍មានតម្លៃសម្រាប់ថ្ងៃនេះរួចហើយ")
    v = RateIndexValue(index_id=idx.id, effective_from=payload.effective_from, value_pct=payload.value_pct, note=payload.note,
                       status="PENDING_APPROVAL", created_by=current_user.id)
    db.add(v)
    await db.flush()
    await _audit(db, request, current_user, "PROPOSE", "RateIndexValue", v.id, None,
                 {"index": idx.code, "effective_from": v.effective_from.isoformat(), "value_pct": str(v.value_pct)}, payload.note)
    await db.commit()
    return ok(await _ri(db, await _index(db, iid), await _names(db), current_user))


@router.get("/rate-index-values/{vid}/preview")
async def preview_rate_value(vid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("accounting", "view")),
                             db: AsyncSession = Depends(get_db)):
    from app.services import repricing
    v = (await db.execute(select(RateIndexValue).where(RateIndexValue.id == vid))).scalar_one_or_none()
    if not v:
        raise not_found("Index value")
    idx = await _index(db, v.index_id)
    return ok({"index": idx.code, "value_pct": str(v.value_pct), "effective_from": v.effective_from.isoformat(),
               "loans": await repricing.preview(db, idx, v.value_pct)})


@router.post("/rate-index-values/{vid}/approve")
async def approve_rate_value(vid: uuid.UUID, payload: NoteIn, request: Request,
                             current_user: CurrentUser = Depends(require_permission("accounting", "approve")), db: AsyncSession = Depends(get_db)):
    """Approve; a value effective today is applied at once, a later one by end of day on its date."""
    from app.services import repricing
    v = (await db.execute(select(RateIndexValue).where(RateIndexValue.id == vid))).scalar_one_or_none()
    if not v:
        raise not_found("Index value")
    assert_transition(RATE_VALUE_TRANSITIONS, v.status, "APPROVED", "Index value")
    assert_not_self_approval(v.created_by, current_user.id)
    if v.effective_from < date.today():
        raise unprocessable("RATE_CHANGE_NOT_PROSPECTIVE", "The effective date has passed; reject it and propose a new value",
                            "ថ្ងៃចូលជាធរមានបានកន្លងផុត")
    v.status, v.decided_by, v.decided_at, v.decision_note = "APPROVED", current_user.id, _now(), payload.comment
    summary = None
    if v.effective_from <= date.today():
        summary = await repricing.apply_value(db, current_user.id, v)
        v.status, v.applied_at, v.applied_summary = "APPLIED", _now(), summary
    await _audit(db, request, current_user, "APPROVE", "RateIndexValue", v.id, {"status": "PENDING_APPROVAL"},
                 {"status": v.status, "repriced": len(summary["repriced"]) if summary else None,
                  "skipped": len(summary["skipped"]) if summary else None}, payload.comment)
    await db.commit()
    return ok(await _ri(db, await _index(db, v.index_id), await _names(db), current_user))


@router.post("/rate-index-values/{vid}/reject")
async def reject_rate_value(vid: uuid.UUID, payload: ReasonIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("accounting", "approve")), db: AsyncSession = Depends(get_db)):
    v = (await db.execute(select(RateIndexValue).where(RateIndexValue.id == vid))).scalar_one_or_none()
    if not v:
        raise not_found("Index value")
    assert_transition(RATE_VALUE_TRANSITIONS, v.status, "REJECTED", "Index value")
    assert_not_self_approval(v.created_by, current_user.id)
    v.status, v.decided_by, v.decided_at, v.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT", "RateIndexValue", v.id, {"status": "PENDING_APPROVAL"}, {"status": "REJECTED"},
                 payload.reason)
    await db.commit()
    return ok(await _ri(db, await _index(db, v.index_id), await _names(db), current_user))
