"""PEN (§6.17, PG-16/PG-20): penalty and late-fee charges per installment, recalculation, and waivers with approval
within role limits (FR-PEN-007, AT-PEN-02). Waiver limits: system settings extra.charges.waiver_limits_usd
({role: amount}); default LOANOFF/COLLOFF 0, BRMGR 100, OWNER unlimited."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import User
from app.models.origination import Loan
from app.models.servicing import ChargeWaiver, PenaltyCharge
from app.schemas.common import ok
from app.services import charges as chg
from app.services import servicing as svc
from app.services.common import assert_not_self_approval, get_system_settings, next_document_number, record_audit_log
from app.services.origination import usd_equivalent
from app.services.posting import q2

router = APIRouter(tags=["Fees & penalties"])
DEFAULT_LIMITS = {"LOANOFF": "0", "COLLOFF": "0", "CASHIER": "0", "BRMGR": "100", "OWNER": None, "SUPER_ADMIN": None}


def _now():
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


async def _loan(db, loan_id: uuid.UUID, user: CurrentUser) -> Loan:
    l = (await db.execute(select(Loan).where(Loan.id == loan_id))).scalar_one_or_none()
    if not l:
        raise not_found("Loan")
    ensure_in_scope(user, l.branch_id, "Loan")
    return l


async def waiver_limit(db, role_code: str) -> Optional[Decimal]:
    s = await get_system_settings(db)
    limits = {**DEFAULT_LIMITS, **(((s.extra or {}).get("charges") or {}).get("waiver_limits_usd") or {})}
    v = limits.get(role_code, "0")
    return None if v is None else Decimal(str(v))


@router.get("/loans/{loan_id}/charges")
async def loan_charges(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("charges", "view")),
                       db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    ctx = await svc.load_ctx(db, loan, current_user.id)
    rows = (await db.execute(select(PenaltyCharge).where(PenaltyCharge.loan_id == loan.id).order_by(
        PenaltyCharge.schedule_version, PenaltyCharge.installment_no, PenaltyCharge.kind))).scalars().all()
    items = [{"no": i.no, "due_date": i.due_date.isoformat(), "fee": str(i.fee), "fee_paid": str(i.fee_paid),
              "fee_unpaid": str(svc.unpaid(i, "FEE")), "penalty": str(i.penalty), "penalty_paid": str(i.penalty_paid),
              "penalty_unpaid": str(svc.unpaid(i, "PENALTY"))} for i in ctx.insts if i.fee or i.penalty]
    my_limit = await waiver_limit(db, current_user.role_code)
    return ok({"rule": chg.penalty_rule(ctx), "installments": items,
               "charges": [{"schedule_version": c.schedule_version, "installment_no": c.installment_no, "kind": c.kind,
                            "charged": str(c.charged), "waived": str(c.waived),
                            "calculated_to": c.calculated_to.isoformat() if c.calculated_to else None} for c in rows],
               "my_waiver_limit_usd": None if my_limit is None else str(my_limit)})


@router.post("/loans/{loan_id}/charges/recalculate")
async def recalculate(loan_id: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("charges", "approve")),
                      db: AsyncSession = Depends(get_db)):
    async with svc.loan_lock(loan_id):
        loan = await _loan(db, loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        if loan.status != "ACTIVE":
            raise conflict("INVALID_STATE", "Only active loans are recalculated", "កម្ចីមិនសកម្ម")
        ctx = await svc.load_ctx(db, loan, current_user.id)
        d = max(date.today(), ctx.bal.accrued_to or date.today())
        await svc.bill_due(ctx, d)
        net = await chg.recalc_penalties(ctx, d, "Manual recalculation")
        await _audit(db, request, current_user, "RECALCULATE_CHARGES", "Loan", loan.id, None, {"net_posted": str(net), "to": d.isoformat()})
        await db.commit()
        return ok({"net_posted": str(net), "calculated_to": d.isoformat()})


# ============================================================================ waivers
class WaiverIn(BaseModel):
    installment_no: int = Field(ge=1)
    component: Literal["FEE", "PENALTY"]
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=5, max_length=1000)


class NoteIn(BaseModel):
    comment: Optional[str] = Field(default=None, max_length=500)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def _wv(w: ChargeWaiver, names: dict, loan: Optional[Loan] = None, user: Optional[CurrentUser] = None, can_decide: bool = False) -> dict:
    return {"id": str(w.id), "number": w.number, "loan_id": str(w.loan_id), "account_no": loan.account_no if loan else None,
            "schedule_version": w.schedule_version, "installment_no": w.installment_no, "component": w.component,
            "amount": str(w.amount), "currency": w.currency, "reason": w.reason, "status": w.status,
            "requested_by": names.get(w.created_by), "requested_at": w.created_at.isoformat(), "decided_by": names.get(w.decided_by),
            "decided_at": w.decided_at.isoformat() if w.decided_at else None, "decision_note": w.decision_note,
            "can_decide": bool(can_decide and user and w.status == "PENDING" and w.created_by != user.id)}


@router.post("/loans/{loan_id}/waivers", status_code=201)
async def request_waiver(loan_id: uuid.UUID, payload: WaiverIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("charges", "create")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    if loan.status != "ACTIVE":
        raise conflict("INVALID_STATE", "Waivers apply to active loans", "ការលើកលែងអនុវត្តលើកម្ចីសកម្ម")
    ctx = await svc.load_ctx(db, loan, current_user.id)
    i = ctx.inst(payload.installment_no)
    if not i:
        raise not_found("Installment")
    unpaid = svc.unpaid(i, payload.component)
    if q2(payload.amount) > unpaid:
        raise unprocessable("WAIVER_EXCEEDS_UNPAID", f"Only {unpaid} {loan.currency} is unpaid on installment {i.no}", "ចំនួនលើកលែងលើសចំនួនមិនទាន់បង់")
    w = ChargeWaiver(number=await next_document_number(db, "WAIVER", "WV"), loan_id=loan.id, branch_id=loan.branch_id,
                     schedule_version=ctx.bal.schedule_version, installment_no=i.no, component=payload.component, amount=q2(payload.amount),
                     currency=loan.currency, reason=payload.reason, status="PENDING", created_by=current_user.id)
    db.add(w)
    await db.flush()
    await _audit(db, request, current_user, "REQUEST_WAIVER", "ChargeWaiver", w.id, None,
                 {"number": w.number, "loan": loan.account_no, "component": w.component, "amount": str(w.amount)}, payload.reason)
    from app.api.v1.notifications import notify
    await notify(db, title=f"Waiver to approve: {loan.account_no}", message=f"{w.component.title()} {w.amount} {w.currency}: {w.reason}",
                 severity="INFO", href="/collections?tab=waivers", role_code="BRMGR", entity_type="ChargeWaiver", entity_id=str(w.id))
    await db.commit()
    return ok(_wv(w, await _names(db), loan, current_user))


@router.get("/waivers")
async def list_waivers(status: Optional[str] = "PENDING", loan_id: Optional[uuid.UUID] = None,
                       current_user: CurrentUser = Depends(require_permission("charges", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(ChargeWaiver, Loan).join(Loan, Loan.id == ChargeWaiver.loan_id).order_by(ChargeWaiver.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(ChargeWaiver.status == status)
    if loan_id:
        stmt = stmt.where(ChargeWaiver.loan_id == loan_id)
    if (s := branch_scope(current_user)) is not None:
        stmt = stmt.where(ChargeWaiver.branch_id == s)
    names = await _names(db)
    can = current_user.has_permission("charges", "approve")
    return ok([_wv(w, names, l, current_user, can) for w, l in (await db.execute(stmt)).all()])


async def _waiver(db, wid, user) -> ChargeWaiver:
    w = (await db.execute(select(ChargeWaiver).where(ChargeWaiver.id == wid))).scalar_one_or_none()
    if not w:
        raise not_found("Waiver")
    ensure_in_scope(user, w.branch_id, "Waiver")
    return w


@router.post("/waivers/{wid}/approve")
async def approve_waiver(wid: uuid.UUID, payload: NoteIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("charges", "approve")), db: AsyncSession = Depends(get_db)):
    w0 = await _waiver(db, wid, current_user)
    async with svc.loan_lock(w0.loan_id):
        loan = await _loan(db, w0.loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        w = await _waiver(db, wid, current_user)
        if w.status != "PENDING":
            raise conflict("INVALID_STATE", f"Waiver is {w.status}", "ការលើកលែងនេះបានសម្រេចរួច")
        assert_not_self_approval(w.created_by, current_user.id)
        from app.services.authority import limit_for
        limit = await limit_for(db, current_user, "WAIVER")  # own, per-user or delegated (FR-AUTH-006)
        usd = await usd_equivalent(db, w.amount, w.currency)
        if limit is not None and usd > limit:
            raise AppException(403, "APPROVAL_LIMIT_EXCEEDED", f"The waiver ({usd} USD) exceeds your waiver limit ({limit} USD)",
                               "ចំនួនលើកលែងលើសដែនកំណត់របស់អ្នក")
        ctx = await svc.load_ctx(db, loan, current_user.id)
        if ctx.bal.schedule_version != w.schedule_version:
            raise conflict("SCHEDULE_CHANGED", "The schedule changed since the request; request the waiver again", "តារាងបានផ្លាស់ប្តូរ")
        i = ctx.inst(w.installment_no)
        if w.amount > svc.unpaid(i, w.component):
            raise conflict("WAIVER_EXCEEDS_UNPAID", "The unpaid amount is now lower than the waiver", "ចំនួនមិនទាន់បង់តិចជាងការលើកលែង")
        today = date.today()
        j = await chg.reduce_charge(ctx, i.no, w.component, w.amount, today, f"{w.component}_WAIVED", "WAIVER", f"Waiver {w.number}: {w.reason}", w.id)
        kind = "PENALTY_INTEREST" if w.component == "PENALTY" else "LATE_FEE"
        pc = (await db.execute(select(PenaltyCharge).where(PenaltyCharge.loan_id == loan.id, PenaltyCharge.schedule_version == w.schedule_version,
                                                           PenaltyCharge.installment_no == i.no, PenaltyCharge.kind == kind))).scalar_one_or_none()
        if pc:
            pc.waived = q2(pc.waived + w.amount)
        w.status, w.decided_by, w.decided_at, w.decision_note, w.journal_id = "APPROVED", current_user.id, _now(), payload.comment, j.id if j else None
        await _audit(db, request, current_user, "APPROVE_WAIVER", "ChargeWaiver", w.id, {"status": "PENDING"},
                     {"status": "APPROVED", "journal": j.number if j else None, "amount": str(w.amount)}, payload.comment)
        from app.services import lifecycle as lc
        await lc.auto_close(ctx)
        await db.commit()
        return ok(_wv(w, await _names(db), loan, current_user))


@router.post("/waivers/{wid}/reject")
async def reject_waiver(wid: uuid.UUID, payload: ReasonIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("charges", "approve")), db: AsyncSession = Depends(get_db)):
    w = await _waiver(db, wid, current_user)
    if w.status != "PENDING":
        raise conflict("INVALID_STATE", f"Waiver is {w.status}", "ការលើកលែងនេះបានសម្រេចរួច")
    assert_not_self_approval(w.created_by, current_user.id)
    w.status, w.decided_by, w.decided_at, w.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT_WAIVER", "ChargeWaiver", w.id, {"status": "PENDING"}, {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_wv(w, await _names(db)))
