"""DISB (§6.10, WF-07): request -> authorise (another user) -> execute -> confirm, with fee deduction, idempotency,
commitment control, atomic posting, schedule anchoring, failure handling and controlled reversal."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.hardening import payment_limit
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import User
from app.models.borrowers import Borrower
from app.models.collateral import CollateralLink, GuaranteeLink
from app.models.ledger import (
    DEFAULT_WATERFALL, DISBURSEMENT_TRANSITIONS, OPEN_DISBURSEMENT, CashierSession, Disbursement, LoanBalance, LoanInstallment,
    LoanTransaction, Repayment,
)
from app.models.origination import LOAN_TRANSITIONS, ApplicationCondition, GeneratedDocument, Loan, LoanApplication, LoanStatusHistory
from app.models.products import LoanProductVersion
from app.schemas.common import ok
from app.services import origination as osvc
from app.services import servicing as svc
from app.services.common import assert_not_self_approval, assert_transition, next_document_number, paginate, record_audit_log
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import cr, dr, get_period, post_journal, q2, reverse_journal

router = APIRouter(tags=["Disbursements"])
ZERO = Decimal("0.00")


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity_id, old=None, new=None, reason=None, entity="Disbursement"):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


async def _loan(db, loan_id: uuid.UUID, user: CurrentUser) -> Loan:
    l = (await db.execute(select(Loan).where(Loan.id == loan_id).options(selectinload(Loan.documents),
                                                                         selectinload(Loan.status_history)))).scalar_one_or_none()
    if not l:
        raise not_found("Loan")
    ensure_in_scope(user, l.branch_id, "Loan")
    return l


async def _disb(db, did: uuid.UUID, user: CurrentUser) -> Disbursement:
    d = (await db.execute(select(Disbursement).where(Disbursement.id == did))).scalar_one_or_none()
    if not d:
        raise not_found("Disbursement")
    ensure_in_scope(user, d.branch_id, "Disbursement")
    return d


def _out(d: Disbursement, names: dict, loan: Optional[Loan] = None, borrower: Optional[Borrower] = None, actions=None) -> dict:
    return {
        "id": str(d.id), "reference": d.reference, "loan_id": str(d.loan_id), "status": d.status, "amount": str(d.amount),
        "currency": d.currency, "method": d.method, "value_date": d.value_date.isoformat(), "fees": d.fees,
        "fee_total": str(d.fee_total), "net_amount": str(d.net_amount), "recipient_name": d.recipient_name,
        "recipient_account": d.recipient_account, "recipient_bank": d.recipient_bank, "note": d.note,
        "requested_by": names.get(d.created_by), "requested_at": d.created_at.isoformat(),
        "authorised_by": names.get(d.authorised_by), "authorised_at": d.authorised_at.isoformat() if d.authorised_at else None,
        "external_reference": d.external_reference, "executed_by": names.get(d.executed_by),
        "confirmed_by": names.get(d.confirmed_by), "confirmed_at": d.confirmed_at.isoformat() if d.confirmed_at else None,
        "failure_reason": d.failure_reason, "reversal_requested_by": names.get(d.reversal_requested_by),
        "reversal_reason": d.reversal_reason, "reversed_by": names.get(d.reversed_by),
        "reversed_at": d.reversed_at.isoformat() if d.reversed_at else None, "journal_id": str(d.journal_id) if d.journal_id else None,
        "refinance_loan_id": str(d.refinance_loan_id) if d.refinance_loan_id else None, "payoff_amount": str(d.payoff_amount or ZERO),
        "account_no": loan.account_no if loan else None,
        "borrower_name_en": borrower.name_en if borrower else None, "borrower_name_km": borrower.name_km if borrower else None,
        "borrower_code": borrower.customer_code if borrower else None,
        **({"actions": actions} if actions is not None else {}),
    }


def _actions(d: Disbursement, user: CurrentUser) -> list[str]:
    can, a = user.has_permission, []
    if d.status == "REQUESTED" and can("disbursements", "approve") and d.created_by != user.id:
        a.append("authorise")
    if d.status in ("REQUESTED", "AUTHORISED") and can("disbursements", "cancel"):
        a.append("cancel")
    if d.status == "AUTHORISED" and can("disbursements", "process"):
        a += ["execute"] if d.method == "BANK_TRANSFER" else ["confirm"]
        a.append("fail")
    if d.status == "TRANSFER_PENDING" and can("disbursements", "process"):
        a += ["confirm", "fail"]
    if d.status == "CONFIRMED" and not d.reversal_requested_by and can("disbursements", "reverse"):
        a.append("request_reversal")
    if d.status == "CONFIRMED" and d.reversal_requested_by and can("disbursements", "approve") and d.reversal_requested_by != user.id:
        a.append("approve_reversal")
    return a


async def _detail(db, d: Disbursement, user: CurrentUser) -> dict:
    loan = (await db.execute(select(Loan).where(Loan.id == d.loan_id))).scalar_one()
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one_or_none()
    return _out(d, await _names(db), loan, b, _actions(d, user))


# ----------------------------------------------------------------------------- checks (FR-DISB-002) and fees (FR-DISB-006)
async def _committed(db, loan: Loan) -> tuple[Decimal, Decimal]:
    """(confirmed principal, principal in open requests)."""
    rows = (await db.execute(select(Disbursement.status, func.sum(Disbursement.amount)).where(Disbursement.loan_id == loan.id)
                             .group_by(Disbursement.status))).all()
    confirmed = sum((q2(a) for s, a in rows if s == "CONFIRMED"), ZERO)
    pending = sum((q2(a) for s, a in rows if s in OPEN_DISBURSEMENT), ZERO)
    return confirmed, pending


def fee_lines(version: LoanProductVersion, amount: Decimal, currency: str) -> list[dict]:
    out = []
    for f in version.fees or []:
        if (f.get("timing") or "DEDUCTED") != "DEDUCTED":
            continue
        if f.get("basis") == "PERCENT":
            amt = q2(Decimal(amount) * Decimal(str(f.get("value") or 0)) / 100)
        else:
            if f.get("currency") and f["currency"] != currency:
                continue
            amt = q2(Decimal(str(f.get("value") or 0)))
        if amt > 0:
            out.append({"code": f.get("code") or "FEE", "basis": f.get("basis"), "rate": str(f.get("value")), "amount": str(amt)})
    return out


async def checks(db, loan: Loan) -> dict:
    version = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == loan.product_version_id))).scalar_one()
    app = (await db.execute(select(LoanApplication).where(LoanApplication.id == loan.application_id))).scalar_one()
    docs = (await db.execute(select(GeneratedDocument).where(GeneratedDocument.loan_id == loan.id))).scalars().all()
    conds = (await db.execute(select(ApplicationCondition).where(ApplicationCondition.application_id == loan.application_id,
                                                                 ApplicationCondition.stage == "PRE_DISBURSEMENT"))).scalars().all()
    open_conds = [c.text for c in conds if c.status == "OPEN"]
    pledged = (await db.execute(select(func.count()).select_from(CollateralLink).where(
        CollateralLink.loan_id == loan.id, CollateralLink.status == "PLEDGED"))).scalar_one()
    guarantors = (await db.execute(select(func.count()).select_from(GuaranteeLink).where(
        GuaranteeLink.loan_id == loan.id, GuaranteeLink.status == "ACTIVE"))).scalar_one()
    need_coll = bool((version.collateral or {}).get("required"))
    need_g = int((version.guarantor or {}).get("min_count") or 0) if (version.guarantor or {}).get("required") else 0
    confirmed, pending = await _committed(db, loan)
    remaining = q2(loan.principal - confirmed - pending)
    tr = tranche_rules(version)
    later_tranche = loan.status == "ACTIVE" and tr["tranches_allowed"]
    # A later tranche is drawn under the agreement signed for the whole commitment (tranche re-amortisations bump the terms version).
    executed = any(d.doc_type == "LOAN_AGREEMENT" and d.executed and (d.terms_version == loan.terms_version or later_tranche) for d in docs)
    items = [
        {"code": "TERMS_ACCEPTED", "ok": loan.status in ("ACCEPTED", "PENDING_DISBURSEMENT") or later_tranche,
         "message": "Borrower accepted the terms", "message_km": "អ្នកខ្ចីបានទទួលយកលក្ខខណ្ឌ"},
        {"code": "AGREEMENT_EXECUTED", "ok": executed, "message": "Executed loan agreement on file",
         "message_km": "មានកិច្ចសន្យាដែលបានចុះហត្ថលេខា"},
        {"code": "CONDITIONS_MET", "ok": not open_conds, "message": "Pre-disbursement conditions fulfilled or waived",
         "message_km": "លក្ខខណ្ឌមុនបញ្ចេញប្រាក់ត្រូវបានបំពេញ", "detail": open_conds},
        {"code": "COLLATERAL_PLEDGED", "ok": (pledged > 0) or not need_coll, "message": "Required collateral pledged",
         "message_km": "ទ្រព្យធានាដែលតម្រូវត្រូវបានដាក់បញ្ចាំ", "detail": {"required": need_coll, "pledged": pledged}},
        {"code": "GUARANTORS_ACTIVE", "ok": guarantors >= need_g, "message": "Required guarantors in place",
         "message_km": "មានអ្នកធានាតាមតម្រូវ", "detail": {"required": need_g, "active": guarantors}},
        {"code": "COMMITMENT_AVAILABLE", "ok": remaining > 0, "message": "Undisbursed commitment remains",
         "message_km": "នៅសល់ទឹកប្រាក់មិនទាន់បញ្ចេញ"},
    ]
    approval_date = app.decided_at.date() if app.decided_at else loan.created_at.date()
    return {"items": items, "passed": all(i["ok"] for i in items), "contractual_principal": str(loan.principal),
            "disbursed": str(confirmed), "pending": str(pending), "remaining": str(remaining),
            "fees": fee_lines(version, remaining if remaining > 0 else loan.principal, loan.currency),
            "approval_date": approval_date.isoformat(), "proposed_date": loan.disbursement_date.isoformat(),
            "tranches_supported": tr["tranches_allowed"], "max_tranches": tr["max_tranches"],
            "tranches_confirmed": await _tranche_count(db, loan), "refinances": await _refinance_info(db, app)}


def tranche_rules(version: LoanProductVersion) -> dict:
    """FR-DISB-008: product setting; tranches are disbursed before the first repayment (BR-CALC-006)."""
    d = version.disbursement or {}
    return {"tranches_allowed": bool(d.get("tranches_allowed")), "max_tranches": int(d.get("max_tranches") or 1)}


async def _tranche_count(db, loan: Loan) -> int:
    return (await db.execute(select(func.count()).select_from(Disbursement).where(Disbursement.loan_id == loan.id,
                                                                                  Disbursement.status == "CONFIRMED"))).scalar_one()


async def _refinance_info(db, app: LoanApplication) -> Optional[dict]:
    if not app.refinances_loan_id:
        return None
    old = (await db.execute(select(Loan).where(Loan.id == app.refinances_loan_id))).scalar_one_or_none()
    return {"loan_id": str(app.refinances_loan_id), "account_no": old.account_no if old else None, "status": old.status if old else None}


def _blocked(chk: dict, skip=("COMMITMENT_AVAILABLE",)) -> None:
    failed = [i for i in chk["items"] if not i["ok"] and i["code"] not in skip]
    if failed:
        raise conflict("DISBURSEMENT_CHECKS_FAILED", "Disbursement checks not met: " + "; ".join(i["message"] for i in failed),
                       "មិនទាន់បំពេញលក្ខខណ្ឌបញ្ចេញប្រាក់", [i["code"] for i in failed])


@router.get("/loans/{loan_id}/disbursement-checks")
async def disbursement_checks(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("disbursements", "view")),
                              db: AsyncSession = Depends(get_db)):
    return ok(await checks(db, await _loan(db, loan_id, current_user)))


@router.get("/disbursements")
async def list_disbursements(status: Optional[str] = None, q: Optional[str] = None, loan_id: Optional[uuid.UUID] = None,
                             page: int = 1, page_size: int = 25,
                             current_user: CurrentUser = Depends(require_permission("disbursements", "view")),
                             db: AsyncSession = Depends(get_db)):
    stmt = select(Disbursement, Loan, Borrower).join(Loan, Loan.id == Disbursement.loan_id).join(Borrower, Borrower.id == Loan.borrower_id)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Disbursement.branch_id == scope)
    if status:
        stmt = stmt.where(Disbursement.status.in_(status.split(",")))
    if loan_id:
        stmt = stmt.where(Disbursement.loan_id == loan_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Disbursement.reference.ilike(like), Loan.account_no.ilike(like), Borrower.name_en.ilike(like),
                              Borrower.name_km.ilike(like), Borrower.customer_code.ilike(like)))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    rows = (await db.execute(stmt.order_by(Disbursement.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).all()
    names = await _names(db)
    counts = dict((await db.execute(select(Disbursement.status, func.count()).where(
        *( [Disbursement.branch_id == scope] if scope is not None else [])).group_by(Disbursement.status))).all())
    data = [_out(d, names, l, b, _actions(d, current_user)) for d, l, b in rows]
    resp = ok(data, page=page, page_size=page_size, total=total)
    resp["counts"] = counts
    return resp


@router.get("/disbursements/{did}")
async def get_disbursement(did: uuid.UUID, current_user: CurrentUser = Depends(require_permission("disbursements", "view")),
                           db: AsyncSession = Depends(get_db)):
    return ok(await _detail(db, await _disb(db, did, current_user), current_user))


# ----------------------------------------------------------------------------- request (FR-DISB-001)
async def _refinance_target(db, app: LoanApplication, loan: Loan, payload) -> Loan:
    """FR-RST-009: checks for a refinancing disbursement (feature on, old loan still active, paid on today's date)."""
    from app.services import refinancing as rf
    if not await rf.enabled(db):
        raise conflict("FEATURE_DISABLED", "Refinancing is switched off (Organisation -> Feature modules)", "មុខងាររៀបចំហិរញ្ញប្បទានឡើងវិញត្រូវបានបិទ")
    old = await rf.check_target(db, loan.borrower_id, app.refinances_loan_id, loan.currency, exclude_application=app.id)
    if payload.value_date != date.today():
        raise unprocessable("VALIDATION_FAILED", "A refinancing disbursement is dated today: the old loan is settled on the same day",
                            "ការបញ្ចេញប្រាក់សម្រាប់រៀបចំហិរញ្ញប្បទានឡើងវិញត្រូវចុះថ្ងៃនេះ", [{"field": "value_date", "code": "MUST_BE_TODAY"}])
    return old


async def _tranche_allowed(db, loan: Loan, value_date: date) -> None:
    """A later tranche: before any repayment (schedule lock, BR-CALC-006) and not dated before the previous tranche."""
    paid = (await db.execute(select(func.count()).select_from(Repayment).where(Repayment.loan_id == loan.id,
                                                                                Repayment.status == "COMPLETED"))).scalar_one()
    if paid:
        raise conflict("SCHEDULE_LOCKED", "Tranches are disbursed before the first repayment; the schedule is now locked",
                       "កាលវិភាគត្រូវបានចាក់សោបន្ទាប់ពីការសងលើកដំបូង")
    last = (await db.execute(select(func.max(Disbursement.value_date)).where(Disbursement.loan_id == loan.id,
                                                                              Disbursement.status == "CONFIRMED"))).scalar_one()
    if last and value_date < last:
        raise unprocessable("VALIDATION_FAILED", f"A tranche cannot be dated before the previous one ({last.isoformat()})",
                            "ដំណាក់កាលមិនអាចចុះថ្ងៃមុនដំណាក់កាលមុន", [{"field": "value_date", "code": "OUT_OF_RANGE"}])


class RequestIn(BaseModel):
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    method: Literal["CASH", "BANK_TRANSFER"]
    value_date: date
    recipient_name: Optional[str] = Field(None, max_length=160)
    recipient_account: Optional[str] = Field(None, max_length=60)
    recipient_bank: Optional[str] = Field(None, max_length=120)
    note: Optional[str] = Field(None, max_length=1000)


@router.post("/loans/{loan_id}/disbursements", status_code=201)
async def request_disbursement(loan_id: uuid.UUID, payload: RequestIn, request: Request,
                               current_user: CurrentUser = Depends(require_permission("disbursements", "create")),
                               db: AsyncSession = Depends(get_db)):
    body = {"loan_id": str(loan_id), **payload.model_dump(mode="json")}
    async with svc.loan_lock(loan_id):
        stored = await idem_lookup(db, request, current_user, "disbursement.request", body)
        if stored is not None:
            return stored
        loan = await _loan(db, loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        chk = await checks(db, loan)
        remaining = Decimal(chk["remaining"])
        if payload.amount > remaining:  # AT-DISB-01
            raise conflict("EXCEEDS_COMMITMENT", f"Amount exceeds the remaining undisbursed commitment ({remaining} {loan.currency})",
                           f"ទឹកប្រាក់លើសពីចំនួនមិនទាន់បញ្ចេញ ({remaining})", {"remaining": str(remaining)})
        _blocked(chk)
        version = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == loan.product_version_id))).scalar_one()
        tr = tranche_rules(version)
        app = (await db.execute(select(LoanApplication).where(LoanApplication.id == loan.application_id))).scalar_one()
        old = None
        if app.refinances_loan_id:
            old = await _refinance_target(db, app, loan, payload)
        if payload.amount != remaining and (not tr["tranches_allowed"] or old is not None):
            raise unprocessable("PARTIAL_DISBURSEMENT_NOT_SUPPORTED",
                                f"Disburse the full contractual principal ({remaining} {loan.currency}); tranches are not enabled"
                                + (" for a refinancing loan" if old is not None else " for this product"),
                                "សូមបញ្ចេញប្រាក់ដើមពេញ ការបញ្ចេញជាដំណាក់កាលមិនទាន់បើក")
        if tr["tranches_allowed"]:
            count = await _tranche_count(db, loan) + (1 if Decimal(chk["pending"]) > 0 else 0)
            if count >= tr["max_tranches"]:
                raise conflict("TRANCHE_LIMIT_REACHED", f"The product allows at most {tr['max_tranches']} tranches",
                               f"ផលិតផលអនុញ្ញាតយ៉ាងច្រើន {tr['max_tranches']} ដំណាក់កាល")
            if Decimal(chk["pending"]) > 0:
                raise conflict("DISBURSEMENT_OPEN", "Finish the open disbursement request first", "សូមបញ្ចប់សំណើបញ្ចេញប្រាក់ដែលកំពុងបើកជាមុន")
            if loan.status == "ACTIVE":
                await _tranche_allowed(db, loan, payload.value_date)
        approval = date.fromisoformat(chk["approval_date"])
        if payload.value_date < approval or payload.value_date > date.today():
            raise unprocessable("VALIDATION_FAILED", f"Disbursement date must be between the approval date ({approval.isoformat()}) and today",
                                "ថ្ងៃបញ្ចេញប្រាក់ត្រូវនៅចន្លោះថ្ងៃអនុម័ត និងថ្ងៃនេះ", [{"field": "value_date", "code": "OUT_OF_RANGE"}])
        if (await get_period(db, payload.value_date)).status != "OPEN":
            raise conflict("PERIOD_CLOSED", "The accounting period of this date is closed", "គ្រាគណនេយ្យនៃថ្ងៃនេះបានបិទ")
        if payload.method == "BANK_TRANSFER" and not payload.recipient_account:
            raise unprocessable("VALIDATION_FAILED", "Recipient bank account is required for a transfer", "ត្រូវការលេខគណនីធនាគារអ្នកទទួល",
                                [{"field": "recipient_account", "code": "REQUIRED"}])
        fees = fee_lines(version, payload.amount, loan.currency)
        fee_total = q2(sum((Decimal(f["amount"]) for f in fees), ZERO))
        if fee_total >= payload.amount:
            raise unprocessable("VALIDATION_FAILED", "Fees exceed the disbursed amount", "កម្រៃលើសទឹកប្រាក់បញ្ចេញ")
        payoff = ZERO
        if old is not None:
            from app.services import refinancing as rf
            payoff = await rf.estimate(db, old, current_user.id, payload.value_date)
            if q2(payload.amount - fee_total - payoff) < 0:
                raise conflict("REFINANCE_PAYOFF_EXCEEDS", f"The payoff of {old.account_no} ({payoff}) is more than the net proceeds "
                               f"({q2(payload.amount - fee_total)})", "ចំនួនទូទាត់ឥណទានចាស់លើសប្រាក់សុទ្ធ", {"payoff": str(payoff)})
        d = Disbursement(reference=await next_document_number(db, "DISBURSEMENT", "DSB"), loan_id=loan.id, branch_id=loan.branch_id,
                         status="REQUESTED", amount=q2(payload.amount), currency=loan.currency, method=payload.method,
                         value_date=payload.value_date, recipient_name=payload.recipient_name, recipient_account=payload.recipient_account,
                         recipient_bank=payload.recipient_bank, fees=fees, fee_total=fee_total,
                         net_amount=q2(payload.amount - fee_total - payoff), refinance_loan_id=old.id if old is not None else None,
                         payoff_amount=payoff, note=payload.note, created_by=current_user.id)
        db.add(d)
        if loan.status == "ACCEPTED":
            assert_transition(LOAN_TRANSITIONS, loan.status, "PENDING_DISBURSEMENT", "Loan")
            loan.status_history.append(LoanStatusHistory(from_status=loan.status, to_status="PENDING_DISBURSEMENT",
                                                         reason=f"Disbursement requested", created_by=current_user.id))
            loan.status = "PENDING_DISBURSEMENT"
        await db.flush()
        await _audit(db, request, current_user, "REQUEST", d.id, None,
                     {"reference": d.reference, "amount": str(d.amount), "fees": str(fee_total), "net": str(d.net_amount), "method": d.method})
        resp = ok(await _detail(db, d, current_user))
        await idem_save(db, request, current_user, "disbursement.request", body, resp)
        await db.commit()
        return resp


class CommentIn(BaseModel):
    comment: Optional[str] = Field(None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class RefIn(BaseModel):
    external_reference: Optional[str] = Field(None, max_length=80)


@router.post("/disbursements/{did}/authorise")
async def authorise(did: uuid.UUID, payload: CommentIn, request: Request,
                    current_user: CurrentUser = Depends(require_permission("disbursements", "approve")),
                    db: AsyncSession = Depends(get_db)):
    """FR-DISB-003: a user other than the requester; unmet conditions block authorisation (BR-DISB-001)."""
    d = await _disb(db, did, current_user)
    assert_transition(DISBURSEMENT_TRANSITIONS, d.status, "AUTHORISED", "Disbursement")
    assert_not_self_approval(d.created_by, current_user.id)
    loan = await _loan(db, d.loan_id, current_user)
    _blocked(await checks(db, loan))
    d.status, d.authorised_by, d.authorised_at = "AUTHORISED", current_user.id, _now()
    await _audit(db, request, current_user, "AUTHORISE", d.id, {"status": "REQUESTED"}, {"status": "AUTHORISED"}, payload.comment)
    await db.commit()
    return ok(await _detail(db, d, current_user))


@router.post("/disbursements/{did}/execute")
async def execute_transfer(did: uuid.UUID, payload: RefIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("disbursements", "process")),
                           db: AsyncSession = Depends(get_db)):
    """FR-DISB-004: bank transfer sent; balances are created only when the transfer is confirmed (BR-DISB-003)."""
    d = await _disb(db, did, current_user)
    if d.method != "BANK_TRANSFER":
        raise conflict("INVALID_STATE", "Cash disbursements are confirmed directly", "ការបញ្ចេញសាច់ប្រាក់ត្រូវបញ្ជាក់ដោយផ្ទាល់")
    if not payload.external_reference:
        raise unprocessable("VALIDATION_FAILED", "Bank transfer reference is required", "ត្រូវការលេខយោងការផ្ទេរប្រាក់",
                            [{"field": "external_reference", "code": "REQUIRED"}])
    assert_transition(DISBURSEMENT_TRANSITIONS, d.status, "TRANSFER_PENDING", "Disbursement")
    d.status, d.external_reference, d.executed_by = "TRANSFER_PENDING", payload.external_reference, current_user.id
    await _audit(db, request, current_user, "EXECUTE_TRANSFER", d.id, {"status": "AUTHORISED"},
                 {"status": "TRANSFER_PENDING", "external_reference": d.external_reference})
    await db.commit()
    return ok(await _detail(db, d, current_user))


async def open_session(db, user: CurrentUser, currency: str) -> Optional[CashierSession]:
    return (await db.execute(select(CashierSession).where(CashierSession.user_id == user.id, CashierSession.currency == currency,
                                                          CashierSession.status == "OPEN"))).scalar_one_or_none()


def session_required(currency: str):
    return conflict("CASHIER_SESSION_REQUIRED", f"Open a cashier session in {currency} before handling cash",
                    f"សូមបើកវគ្គបេឡាជា {currency} មុនពេលដោះស្រាយសាច់ប្រាក់")


async def activate(db, request, user: CurrentUser, loan: Loan, d: Disbursement) -> None:
    """FR-DISB-005/011: ledger rows, deducted fees, schedule from the actual date, journal and loan Active — one transaction."""
    version = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == loan.product_version_id))).scalar_one()
    if loan.status == "ACTIVE":  # FR-DISB-008: a later tranche
        await _activate_tranche(db, request, user, loan, d, version)
        return
    t = loan.terms_snapshot or {}
    note = None
    if d.amount != loan.principal:  # first tranche: the schedule runs on what is disbursed (FR-DISB-008)
        sched = await osvc.schedule_for(db, version, amount=d.amount, currency=loan.currency, term=loan.term,
                                        frequency=loan.frequency, amortisation=loan.amortisation, rate=loan.rate,
                                        grace_type=t.get("grace_type") or "NONE", grace_periods=int(t.get("grace_periods") or 0),
                                        disbursement_date=d.value_date, first_due_date=None, branch_id=loan.branch_id)
        note = f"First tranche of {d.amount} {loan.currency} (commitment {loan.principal}); schedule on the amount disbursed"
        loan.schedule = sched
        loan.disbursement_date = d.value_date
        loan.first_due_date = date.fromisoformat(sched["installments"][0]["due_date"])
    elif d.value_date != loan.disbursement_date:
        sched = await osvc.schedule_for(db, version, amount=loan.principal, currency=loan.currency, term=loan.term,
                                        frequency=loan.frequency, amortisation=loan.amortisation, rate=loan.rate,
                                        grace_type=t.get("grace_type") or "NONE", grace_periods=int(t.get("grace_periods") or 0),
                                        disbursement_date=d.value_date, first_due_date=None, branch_id=loan.branch_id)
        note = f"Schedule re-anchored from {loan.disbursement_date.isoformat()} to the actual disbursement date {d.value_date.isoformat()}"
        loan.schedule = sched
        loan.disbursement_date = d.value_date
        loan.first_due_date = date.fromisoformat(sched["installments"][0]["due_date"])
    bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan.id))).scalar_one_or_none()
    waterfall = dict((version.delinquency or {}).get("waterfall") or DEFAULT_WATERFALL)
    if bal is None:
        bal = LoanBalance(loan_id=loan.id, currency=loan.currency, waterfall=waterfall, schedule_version=1, created_by=user.id,
                          principal_disbursed=ZERO, principal_outstanding=ZERO, interest_accrued=ZERO, interest_due=ZERO,
                          interest_paid=ZERO, fees_outstanding=ZERO, penalties_outstanding=ZERO, unapplied=ZERO,
                          amount_received=ZERO, last_seq=0)
        db.add(bal)
        await db.flush()
    else:  # re-disbursement after an approved reversal: new schedule version
        bal.schedule_version += 1
        bal.waterfall = waterfall
    bal.accrued_to, bal.activated_on = d.value_date, d.value_date
    prev = d.value_date
    for r in loan.schedule["installments"]:
        due = date.fromisoformat(r["due_date"])
        db.add(LoanInstallment(loan_id=loan.id, schedule_version=bal.schedule_version, no=r["no"], period_start=prev, due_date=due,
                               payment_due_date=date.fromisoformat(r["payment_due_date"]), principal=q2(Decimal(r["principal"])),
                               interest=q2(Decimal(r["interest"])), created_by=user.id))
        prev = due
    await db.flush()
    ctx = await svc.load_ctx(db, loan, user.id)
    j = await ctx.journal(d.value_date, "DISBURSEMENT", d.id, f"Disbursement {d.reference}", _disbursement_lines(ctx, d))
    ctx.txn("DISBURSEMENT", "PRINCIPAL", d.amount, d.value_date, "DISBURSEMENT", d.id, journal_id=j.id)
    for f in d.fees:
        ctx.txn("FEE_CHARGED", "FEE", Decimal(f["amount"]), d.value_date, "DISBURSEMENT", d.id, journal_id=j.id, note=f["code"])
        ctx.txn("FEE_DEDUCTED", "FEE", -Decimal(f["amount"]), d.value_date, "DISBURSEMENT", d.id, journal_id=j.id,
                note=f"{f['code']} settled by deduction")
    d.journal_id = j.id
    # Installments already due (backdated disbursement) are accrued and billed straight away.
    await svc.accrue(ctx, date.today())
    await svc.bill_due(ctx, date.today())
    assert_transition(LOAN_TRANSITIONS, loan.status, "ACTIVE", "Loan")
    loan.status_history.append(LoanStatusHistory(from_status=loan.status, to_status="ACTIVE",
                                                 reason=f"Disbursement {d.reference} confirmed" + (f". {note}" if note else ""),
                                                 created_by=user.id))
    loan.status = "ACTIVE"
    await _audit(db, request, user, "ACTIVATE", loan.id, {"status": "PENDING_DISBURSEMENT"},
                 {"status": "ACTIVE", "disbursement": d.reference, "journal": j.number, "schedule_note": note}, entity="Loan")


def _disbursement_lines(ctx, d: Disbursement) -> list:
    from app.services.recognition import disbursement_fee_lines
    lines = [dr("LOAN_PRINCIPAL", d.amount)]
    if d.net_amount > 0:
        lines.append(cr(d.method, d.net_amount))
    if (d.payoff_amount or ZERO) > 0:  # FR-RST-009: the old loan's payoff goes through the refinancing clearing account
        lines.append(cr("REFINANCE", d.payoff_amount, "Payoff of the refinanced loan"))
    return lines + disbursement_fee_lines(ctx.policy, d.fees)


async def _activate_tranche(db, request, user: CurrentUser, loan: Loan, d: Disbursement, version: LoanProductVersion) -> None:
    from app.services import lifecycle as lc
    await _tranche_allowed(db, loan, d.value_date)
    ctx = await svc.load_ctx(db, loan, user.id)
    await lc.bring_to(ctx, d.value_date)
    j = await ctx.journal(d.value_date, "DISBURSEMENT", d.id, f"Disbursement {d.reference} (tranche)", _disbursement_lines(ctx, d))
    ctx.txn("DISBURSEMENT", "PRINCIPAL", d.amount, d.value_date, "DISBURSEMENT", d.id, journal_id=j.id, note="Tranche")
    for f in d.fees:
        ctx.txn("FEE_CHARGED", "FEE", Decimal(f["amount"]), d.value_date, "DISBURSEMENT", d.id, journal_id=j.id, note=f["code"])
        ctx.txn("FEE_DEDUCTED", "FEE", -Decimal(f["amount"]), d.value_date, "DISBURSEMENT", d.id, journal_id=j.id,
                note=f"{f['code']} settled by deduction")
    d.journal_id = j.id
    m, v = await lc.apply_tranche(ctx, d, version)
    ctx.loan.terms_snapshot = {**(ctx.loan.terms_snapshot or {}), "principal_disbursed": str(ctx.bal.principal_disbursed)}
    await _audit(db, request, user, "TRANCHE", loan.id, None,
                 {"disbursement": d.reference, "amount": str(d.amount), "journal": j.number, "schedule_version": v,
                  "modification": m.number, "disbursed_total": str(ctx.bal.principal_disbursed)}, entity="Loan")


@router.post("/disbursements/{did}/confirm", dependencies=[Depends(payment_limit)])
async def confirm(did: uuid.UUID, payload: RefIn, request: Request,
                  current_user: CurrentUser = Depends(require_permission("disbursements", "process")),
                  db: AsyncSession = Depends(get_db)):
    body = {"disbursement_id": str(did), **payload.model_dump(mode="json")}
    d0 = await _disb(db, did, current_user)
    async with svc.loan_lock(d0.loan_id):
        stored = await idem_lookup(db, request, current_user, "disbursement.confirm", body)
        if stored is not None:  # AT-DISB-02
            return stored
        await svc.lock_loan(db, d0.loan_id)
        d = await _disb(db, did, current_user)
        await db.refresh(d)
        if d.status == "CONFIRMED":
            raise conflict("DUPLICATE_DISBURSEMENT", f"Disbursement {d.reference} is already confirmed", "ការបញ្ចេញប្រាក់នេះបានបញ្ជាក់រួច")
        assert_transition(DISBURSEMENT_TRANSITIONS, d.status, "CONFIRMED", "Disbursement")
        if d.method == "BANK_TRANSFER" and d.status != "TRANSFER_PENDING":
            raise conflict("INVALID_STATE", "Record the bank transfer reference before confirming", "សូមកត់ត្រាលេខយោងការផ្ទេរមុន")
        loan = await _loan(db, d.loan_id, current_user)
        confirmed, _ = await _committed(db, loan)
        if q2(confirmed + d.amount) > loan.principal:
            raise conflict("EXCEEDS_COMMITMENT", "Confirming would exceed the contractual principal", "លើសប្រាក់ដើមតាមកិច្ចសន្យា")
        refi = None
        if d.refinance_loan_id:
            refi = await _settle_refinanced(db, current_user, loan, d)
        if d.method == "CASH" and d.net_amount > 0:
            s = await open_session(db, current_user, d.currency)
            if not s:
                raise session_required(d.currency)
            from app.api.v1.repayments import _session_totals
            available = Decimal((await _session_totals(db, s))["expected_now"])
            if d.net_amount > available:
                raise conflict("INSUFFICIENT_CASH", f"The session holds {available} {d.currency}; {d.net_amount} is needed",
                               "សាច់ប្រាក់ក្នុងវគ្គមិនគ្រប់គ្រាន់", {"available": str(available)})
            d.cashier_session_id = s.id
            d.executed_by = current_user.id
        if payload.external_reference:
            d.external_reference = payload.external_reference
        d.status, d.confirmed_by, d.confirmed_at = "CONFIRMED", current_user.id, _now()
        await activate(db, request, current_user, loan, d)
        await _audit(db, request, current_user, "CONFIRM", d.id, {"status": "AUTHORISED"},
                     {"status": "CONFIRMED", "net": str(d.net_amount), "fees": str(d.fee_total),
                      **({"refinanced": refi} if refi else {})})
        resp = ok(await _detail(db, d, current_user))
        await idem_save(db, request, current_user, "disbursement.confirm", body, resp)
        await db.commit()
        return resp


async def _settle_refinanced(db, user: CurrentUser, loan: Loan, d: Disbursement) -> dict:
    """FR-RST-009: settle the old loan on the value date first; the payoff is taken out of the proceeds."""
    from app.services import refinancing as rf
    if d.value_date != date.today():
        raise conflict("REFINANCE_DATE", "A refinancing disbursement is confirmed on its value date; cancel it and request a new one",
                       "ការបញ្ចេញប្រាក់សម្រាប់រៀបចំហិរញ្ញប្បទានឡើងវិញត្រូវបញ្ជាក់នៅថ្ងៃដដែល")
    old = (await db.execute(select(Loan).where(Loan.id == d.refinance_loan_id))).scalar_one()
    if old.status != "ACTIVE":
        raise conflict("REFINANCE_TARGET_INVALID", f"Loan {old.account_no} is {old.status}; cancel this disbursement",
                       "ឥណទានចាស់មិនសកម្មទៀតទេ")
    async with svc.loan_lock(old.id):
        await svc.lock_loan(db, old.id)
        rep, payoff = await rf.settle(db, user.id, old, d.value_date, loan, d.reference)
    net = q2(d.amount - d.fee_total - payoff)
    if net < 0:
        raise conflict("REFINANCE_PAYOFF_EXCEEDS", f"The payoff of {old.account_no} is now {payoff}, more than the net proceeds",
                       "ចំនួនទូទាត់ឥណទានចាស់លើសប្រាក់សុទ្ធ", {"payoff": str(payoff)})
    d.payoff_amount, d.net_amount = payoff, net
    return {"loan": old.account_no, "receipt_no": rep.receipt_no, "payoff": str(payoff), "status": old.status}


@router.post("/disbursements/{did}/fail")
async def fail(did: uuid.UUID, payload: ReasonIn, request: Request,
               current_user: CurrentUser = Depends(require_permission("disbursements", "process")),
               db: AsyncSession = Depends(get_db)):
    """FR-DISB-009 / AT-DISB-03: no balance is created; the loan stays Pending Disbursement and a new request is allowed."""
    d = await _disb(db, did, current_user)
    prev = d.status
    assert_transition(DISBURSEMENT_TRANSITIONS, d.status, "FAILED", "Disbursement")
    d.status, d.failure_reason = "FAILED", payload.reason
    await _audit(db, request, current_user, "FAIL", d.id, {"status": prev}, {"status": "FAILED"}, payload.reason)
    await db.commit()
    return ok(await _detail(db, d, current_user))


@router.post("/disbursements/{did}/cancel")
async def cancel(did: uuid.UUID, payload: ReasonIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("disbursements", "cancel")),
                 db: AsyncSession = Depends(get_db)):
    d = await _disb(db, did, current_user)
    prev = d.status
    assert_transition(DISBURSEMENT_TRANSITIONS, d.status, "CANCELLED", "Disbursement")
    d.status, d.failure_reason = "CANCELLED", payload.reason
    await _audit(db, request, current_user, "CANCEL", d.id, {"status": prev}, {"status": "CANCELLED"}, payload.reason)
    await db.commit()
    return ok(await _detail(db, d, current_user))


@router.post("/disbursements/{did}/reversal-request")
async def request_reversal(did: uuid.UUID, payload: ReasonIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("disbursements", "reverse")),
                           db: AsyncSession = Depends(get_db)):
    d = await _disb(db, did, current_user)
    if d.status != "CONFIRMED" or d.reversal_requested_by:
        raise conflict("INVALID_STATE", "Only a confirmed disbursement without a pending request can be reversed",
                       "អាចបង្វិលបានតែការបញ្ចេញដែលបានបញ្ជាក់")
    await _reversal_allowed(db, d)
    d.reversal_requested_by, d.reversal_reason = current_user.id, payload.reason
    await _audit(db, request, current_user, "REQUEST_REVERSAL", d.id, None, {"reason": payload.reason}, payload.reason)
    await db.commit()
    return ok(await _detail(db, d, current_user))


async def _reversal_allowed(db, d: Disbursement) -> None:
    if d.refinance_loan_id:
        raise conflict("REVERSAL_NOT_SUPPORTED", "A refinancing disbursement cannot be reversed here: the old loan was settled by it. "
                       "Correct it with a manual journal and a reopening of the old loan", "មិនអាចបង្វិលការបញ្ចេញប្រាក់សម្រាប់រៀបចំហិរញ្ញប្បទានឡើងវិញបានទេ")
    others = (await db.execute(select(func.count()).select_from(Disbursement).where(Disbursement.loan_id == d.loan_id,
                                                                                     Disbursement.status == "CONFIRMED",
                                                                                     Disbursement.id != d.id))).scalar_one()
    if others:
        raise conflict("REVERSAL_NOT_SUPPORTED", "This loan has more than one tranche; tranches cannot be reversed one by one",
                       "ឥណទាននេះមានច្រើនដំណាក់កាល មិនអាចបង្វិលម្តងមួយបានទេ")
    paid = (await db.execute(select(func.count()).select_from(Repayment).where(Repayment.loan_id == d.loan_id,
                                                                                Repayment.status == "COMPLETED"))).scalar_one()
    if paid:
        raise conflict("REPAYMENTS_EXIST", "A disbursement can be reversed only before any repayment",
                       "អាចបង្វិលការបញ្ចេញប្រាក់បានតែមុនការសង")


@router.post("/disbursements/{did}/reverse")
async def reverse(did: uuid.UUID, payload: CommentIn, request: Request,
                  current_user: CurrentUser = Depends(require_permission("disbursements", "approve")),
                  db: AsyncSession = Depends(get_db)):
    """FR-DISB-010: approved by another user; mirror ledger rows and journal; loan back to Pending Disbursement."""
    d0 = await _disb(db, did, current_user)
    async with svc.loan_lock(d0.loan_id):
        await svc.lock_loan(db, d0.loan_id)
        d = await _disb(db, did, current_user)
        if d.status != "CONFIRMED" or not d.reversal_requested_by:
            raise conflict("INVALID_STATE", "Request the reversal first", "សូមស្នើសុំការបង្វិលជាមុន")
        assert_not_self_approval(d.reversal_requested_by, current_user.id)
        await _reversal_allowed(db, d)
        loan = await _loan(db, d.loan_id, current_user)
        ctx = await svc.load_ctx(db, loan, current_user.id)
        rows = (await db.execute(select(LoanTransaction).where(LoanTransaction.loan_id == loan.id))).scalars().all()
        done = {r.reversal_of_id for r in rows if r.reversal_of_id}
        # Accrual and billing journals of this short-lived activation are reversed with the disbursement.
        jids = []
        for r in rows:
            if r.reversal_of_id or r.id in done:
                continue
            if r.journal_id and r.journal_id not in jids:
                jids.append(r.journal_id)
        rev_map = {}
        for jid in jids:
            rj = await reverse_journal(db, jid, user_id=current_user.id, reason=f"Disbursement {d.reference} reversed",
                                       value_date=date.today(), source_type="DISBURSEMENT_REVERSAL")
            rev_map[jid] = rj.id if rj else None
        for r in rows:
            if r.reversal_of_id or r.id in done:
                continue
            ctx.txn("REVERSAL", r.component, -r.amount, r.value_date, r.source_type, r.source_id, installment_no=r.installment_no,
                    journal_id=rev_map.get(r.journal_id), reversal_of_id=r.id, note=f"Disbursement {d.reference} reversed")
        for i in ctx.insts:
            i.billed, i.interest_accrued = False, ZERO
        d.status, d.reversed_by, d.reversed_at = "REVERSED", current_user.id, _now()
        assert_transition(LOAN_TRANSITIONS, loan.status, "PENDING_DISBURSEMENT", "Loan")
        loan.status_history.append(LoanStatusHistory(from_status=loan.status, to_status="PENDING_DISBURSEMENT",
                                                     reason=f"Disbursement {d.reference} reversed: {d.reversal_reason}",
                                                     created_by=current_user.id))
        loan.status = "PENDING_DISBURSEMENT"
        await _audit(db, request, current_user, "REVERSE", d.id, {"status": "CONFIRMED"}, {"status": "REVERSED"}, payload.comment)
        await db.commit()
        return ok(await _detail(db, d, current_user))
