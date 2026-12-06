"""WF-15 write-off and recovery (phase 7): proposal with collection history (ACCT), Owner approval by another user,
write-off transactions and journals, recoveries on written-off loans (cash received), RPT-30."""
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
from app.core.exceptions import conflict, not_found, unprocessable
from app.core.hardening import payment_limit
from app.models.auth import User
from app.models.ledger import Repayment
from app.models.origination import Loan
from app.models.servicing import WRITE_OFF_METHODS, WRITE_OFF_TRANSITIONS, WriteOff
from app.schemas.common import ok
from app.services import lifecycle as lc
from app.services import servicing as svc
from app.services import writeoff as wsvc
from app.services.common import assert_not_self_approval, assert_transition, next_document_number, record_audit_log
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import get_period, q2

router = APIRouter(tags=["Write-off & recovery"])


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


def _wo(w: WriteOff, names: dict, loan: Optional[Loan] = None, user: Optional[CurrentUser] = None) -> dict:
    acts = []
    if user and w.status == "PENDING_APPROVAL":
        if user.has_permission("writeoffs", "approve") and w.created_by != user.id:
            acts += ["approve", "reject"]
        if w.created_by == user.id or user.has_permission("writeoffs", "cancel"):
            acts.append("cancel")
    return {"id": str(w.id), "number": w.number, "loan_id": str(w.loan_id), "account_no": loan.account_no if loan else None,
            "currency": w.currency, "status": w.status, "reason": w.reason, "method": w.method, "dpd": w.dpd,
            "threshold_days": w.threshold_days, "below_threshold": w.below_threshold, "proposed_amounts": w.proposed_amounts,
            "collection_history": w.collection_history, "amounts": w.amounts, "total": str(w.total) if w.total is not None else None,
            "value_date": w.value_date.isoformat() if w.value_date else None, "proposed_by": names.get(w.created_by),
            "proposed_at": w.created_at.isoformat() if w.created_at else None, "decided_by": names.get(w.decided_by),
            "decided_at": w.decided_at.isoformat() if w.decided_at else None, "decision_note": w.decision_note, "actions": acts}


@router.get("/loans/{loan_id}/write-off")
async def write_off_status(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("writeoffs", "view")),
                           db: AsyncSession = Depends(get_db)):
    """Criteria check (DPD against the product's write-off days), outstanding amounts, collection history, proposals, recoveries."""
    loan = await _loan(db, loan_id, current_user)
    ctx = await svc.load_ctx(db, loan, current_user.id)
    out = await wsvc.check(db, ctx, date.today())
    names = await _names(db)
    wos = (await db.execute(select(WriteOff).where(WriteOff.loan_id == loan.id).order_by(WriteOff.created_at.desc()))).scalars().all()
    recs = (await db.execute(select(Repayment).where(Repayment.loan_id == loan.id, Repayment.kind == "RECOVERY")
                             .order_by(Repayment.value_date.desc(), Repayment.created_at.desc()))).scalars().all()
    pending = any(w.status == "PENDING_APPROVAL" for w in wos)
    return ok({**out, "loan_status": loan.status, "written_off": str(q2(ctx.bal.written_off)),
               "recovered": str(await wsvc.recovered(db, loan.id)),
               "can_propose": loan.status == "ACTIVE" and not pending and current_user.has_permission("writeoffs", "create"),
               "can_record_recovery": loan.status == "WRITTEN_OFF" and current_user.has_permission("writeoffs", "process"),
               "write_offs": [_wo(w, names, loan, current_user) for w in wos],
               "recoveries": [{"id": str(r.id), "receipt_no": r.receipt_no, "amount": str(r.amount), "currency": r.currency,
                               "method": r.method, "value_date": r.value_date.isoformat(), "status": r.status,
                               "external_reference": r.external_reference, "received_by": names.get(r.created_by)} for r in recs]})


class ProposeIn(BaseModel):
    reason: str = Field(..., min_length=10, max_length=2000)
    method: Optional[Literal["ALLOWANCE", "DIRECT"]] = None


@router.post("/loans/{loan_id}/write-offs", status_code=201)
async def propose_write_off(loan_id: uuid.UUID, payload: ProposeIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("writeoffs", "create")),
                            db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    if loan.status != "ACTIVE":
        raise conflict("INVALID_STATE", "Only active loans can be written off", "អាចលុបចោលបានតែឥណទានសកម្ម")
    if (await db.execute(select(WriteOff).where(WriteOff.loan_id == loan.id, WriteOff.status == "PENDING_APPROVAL"))).scalars().first():
        raise conflict("WRITE_OFF_PENDING", "A write-off proposal for this loan is already waiting for approval", "មានសំណើលុបចោលរង់ចាំរួចហើយ")
    ctx = await svc.load_ctx(db, loan, current_user.id)
    info = await wsvc.check(db, ctx, date.today())
    if Decimal(info["outstanding"]["total"]) <= 0:
        raise conflict("NOTHING_TO_WRITE_OFF", "The loan has no outstanding balance", "ឥណទានគ្មានសមតុល្យនៅសល់")
    method = payload.method or info["method"]
    if method not in WRITE_OFF_METHODS:
        raise unprocessable("VALIDATION_FAILED", "Unknown write-off method", "វិធីលុបចោលមិនត្រឹមត្រូវ")
    w = WriteOff(number=await next_document_number(db, "WRITE_OFF", "WO"), loan_id=loan.id, branch_id=loan.branch_id, currency=loan.currency,
                 status="PENDING_APPROVAL", reason=payload.reason.strip(), method=method, dpd=info["dpd"],
                 threshold_days=info["threshold_days"], below_threshold=not info["meets_criteria"],
                 proposed_amounts=info["outstanding"], collection_history=info["collection_history"], created_by=current_user.id)
    db.add(w)
    await db.flush()
    await _audit(db, request, current_user, "PROPOSE_WRITE_OFF", "WriteOff", w.id, None,
                 {"number": w.number, "loan": loan.account_no, "dpd": w.dpd, "below_threshold": w.below_threshold,
                  "total": info["outstanding"]["total"]}, payload.reason)
    from app.api.v1.notifications import notify
    await notify(db, title=f"Write-off proposal {w.number} for {loan.account_no}", message=payload.reason[:300], severity="WARNING",
                 href="/write-offs", role_code="OWNER", entity_type="WriteOff", entity_id=str(w.id))
    await db.commit()
    return ok(_wo(w, await _names(db), loan, current_user))


@router.get("/write-offs")
async def list_write_offs(status: Optional[str] = None, current_user: CurrentUser = Depends(require_permission("writeoffs", "view")),
                          db: AsyncSession = Depends(get_db)):
    stmt = select(WriteOff, Loan).join(Loan, Loan.id == WriteOff.loan_id).order_by(WriteOff.created_at.desc()).limit(300)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(WriteOff.branch_id == scope)
    if status:
        stmt = stmt.where(WriteOff.status.in_(status.split(",")))
    names = await _names(db)
    return ok([_wo(w, names, l, current_user) for w, l in (await db.execute(stmt)).all()])


async def _get(db, wid: uuid.UUID, user: CurrentUser) -> WriteOff:
    w = (await db.execute(select(WriteOff).where(WriteOff.id == wid))).scalar_one_or_none()
    if not w:
        raise not_found("Write-off")
    ensure_in_scope(user, w.branch_id, "Write-off")
    return w


@router.get("/write-offs/{wid}")
async def get_write_off(wid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("writeoffs", "view")),
                        db: AsyncSession = Depends(get_db)):
    w = await _get(db, wid, current_user)
    return ok(_wo(w, await _names(db), await _loan(db, w.loan_id, current_user), current_user))


class NoteIn(BaseModel):
    comment: Optional[str] = Field(None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


@router.post("/write-offs/{wid}/approve")
async def approve_write_off(wid: uuid.UUID, payload: NoteIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("writeoffs", "approve")),
                            db: AsyncSession = Depends(get_db)):
    """WF-15 steps 3-4: Owner approval (never the proposer), then write-off transactions and journals."""
    w0 = await _get(db, wid, current_user)
    body = {"write_off_id": str(wid), **payload.model_dump(mode="json")}
    async with svc.loan_lock(w0.loan_id):
        stored = await idem_lookup(db, request, current_user, "writeoff.approve", body)
        if stored is not None:
            return stored
        loan = await _loan(db, w0.loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        w = await _get(db, wid, current_user)
        assert_transition(WRITE_OFF_TRANSITIONS, w.status, "EXECUTED", "Write-off")
        assert_not_self_approval(w.created_by, current_user.id)
        if loan.status != "ACTIVE":
            raise conflict("INVALID_STATE", f"The loan is {loan.status}", "ឥណទានមិនសកម្ម")
        today = date.today()
        if (await get_period(db, today)).status != "OPEN":
            raise conflict("PERIOD_CLOSED", "The accounting period of today is closed", "គ្រាគណនេយ្យបានបិទ")
        ctx = await svc.load_ctx(db, loan, current_user.id)
        from app.services import authority
        from app.services.origination import usd_equivalent
        await authority.check(db, current_user, "WRITE_OFF", await usd_equivalent(db, Decimal(wsvc.outstanding(ctx)["total"]), loan.currency),
                              "USD", "The write-off")  # FR-AUTH-006
        result = await wsvc.execute(ctx, w, today)
        await lc._status(ctx, "WRITTEN_OFF", f"Write-off {w.number}: {w.reason}"[:500])
        w.status, w.decided_by, w.decided_at, w.decision_note = "EXECUTED", current_user.id, _now(), payload.comment
        await db.flush()
        await _audit(db, request, current_user, "APPROVE_WRITE_OFF", "WriteOff", w.id, {"status": "PENDING_APPROVAL"},
                     {"status": "EXECUTED", "loan_status": "WRITTEN_OFF", **result, "amounts": w.amounts}, payload.comment)
        resp = ok(_wo(w, await _names(db), loan, current_user))
        await idem_save(db, request, current_user, "writeoff.approve", body, resp)
        await db.commit()
        return resp


@router.post("/write-offs/{wid}/reject")
async def reject_write_off(wid: uuid.UUID, payload: ReasonIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("writeoffs", "approve")),
                           db: AsyncSession = Depends(get_db)):
    w = await _get(db, wid, current_user)
    assert_transition(WRITE_OFF_TRANSITIONS, w.status, "REJECTED", "Write-off")
    assert_not_self_approval(w.created_by, current_user.id)
    w.status, w.decided_by, w.decided_at, w.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT_WRITE_OFF", "WriteOff", w.id, {"status": "PENDING_APPROVAL"}, {"status": "REJECTED"},
                 payload.reason)
    await db.commit()
    return ok(_wo(w, await _names(db), await _loan(db, w.loan_id, current_user), current_user))


@router.post("/write-offs/{wid}/cancel")
async def cancel_write_off(wid: uuid.UUID, payload: ReasonIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("writeoffs", "create")),
                           db: AsyncSession = Depends(get_db)):
    w = await _get(db, wid, current_user)
    if w.created_by != current_user.id and not current_user.has_permission("writeoffs", "cancel"):
        raise conflict("NOT_PROPOSER", "Only the proposer can withdraw the proposal", "មានតែអ្នកស្នើទេដែលអាចដកសំណើ")
    assert_transition(WRITE_OFF_TRANSITIONS, w.status, "CANCELLED", "Write-off")
    w.status, w.decision_note = "CANCELLED", payload.reason
    await _audit(db, request, current_user, "CANCEL_WRITE_OFF", "WriteOff", w.id, {"status": "PENDING_APPROVAL"}, {"status": "CANCELLED"},
                 payload.reason)
    await db.commit()
    return ok(_wo(w, await _names(db), await _loan(db, w.loan_id, current_user), current_user))


class RecoveryIn(BaseModel):
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    method: Literal["CASH", "BANK_TRANSFER", "WALLET"]
    value_date: date = Field(default_factory=date.today)
    external_reference: Optional[str] = Field(None, max_length=80)
    payer_name: Optional[str] = Field(None, max_length=160)
    note: Optional[str] = Field(None, max_length=1000)


@router.post("/loans/{loan_id}/recoveries", status_code=201, dependencies=[Depends(payment_limit)])
async def record_recovery(loan_id: uuid.UUID, payload: RecoveryIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("writeoffs", "process")),
                          db: AsyncSession = Depends(get_db)):
    """WF-15 step 5: cash received on a written-off loan (receipt kind RECOVERY; reversible through the normal reversal request)."""
    body = {"loan_id": str(loan_id), **payload.model_dump(mode="json")}
    async with svc.loan_lock(loan_id):
        stored = await idem_lookup(db, request, current_user, "recovery.create", body)
        if stored is not None:
            return stored
        loan = await _loan(db, loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        if loan.status != "WRITTEN_OFF":
            raise conflict("INVALID_STATE", "Recoveries are recorded only on written-off loans; use a repayment", "ប្រើការសងប្រាក់ធម្មតា")
        from app.api.v1.lifecycle import _cash_checks
        session = await _cash_checks(db, current_user, loan, payload.method, payload.value_date, payload.external_reference)
        if loan.currency == "KHR" and payload.amount != payload.amount.to_integral_value():
            raise unprocessable("VALIDATION_FAILED", "KHR amounts have no decimals", "ប្រាក់រៀលមិនមានខ្ទង់ទសភាគ")
        if payload.external_reference:
            dup = (await db.execute(select(Repayment).where(Repayment.method == payload.method,
                                                            Repayment.external_reference == payload.external_reference,
                                                            Repayment.status != "REVERSED"))).scalars().first()
            if dup:
                raise conflict("DUPLICATE_REFERENCE", f"Reference {payload.external_reference} was already used by receipt {dup.receipt_no}",
                               "លេខយោងនេះត្រូវបានប្រើរួច", {"receipt_no": dup.receipt_no})
        ctx = await svc.load_ctx(db, loan, current_user.id)
        rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                        amount=q2(payload.amount), currency=loan.currency, method=payload.method, value_date=payload.value_date,
                        external_reference=payload.external_reference, payer_name=payload.payer_name,
                        note=payload.note or "Recovery on written-off loan", status="COMPLETED", kind="RECOVERY",
                        cashier_session_id=session.id if session else None, created_by=current_user.id)
        db.add(rep)
        await db.flush()
        await db.refresh(rep, attribute_names=["allocations"])
        await wsvc.record_recovery(ctx, rep)
        rep.balances_after = svc.cache_view(ctx)
        await db.flush()
        await _audit(db, request, current_user, "RECORD_RECOVERY", "Repayment", rep.id, None,
                     {"receipt_no": rep.receipt_no, "loan": loan.account_no, "amount": str(rep.amount), "method": rep.method})
        resp = ok({"id": str(rep.id), "receipt_no": rep.receipt_no, "amount": str(rep.amount), "currency": rep.currency,
                   "written_off_remaining": str(q2(ctx.bal.written_off)), "recovered": str(await wsvc.recovered(db, loan.id))})
        await idem_save(db, request, current_user, "recovery.create", body, resp)
        await db.commit()
        return resp
