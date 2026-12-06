"""PAY (§6.12, WF-08/09), loan servicing views (§6.13) and cashier sessions (§12.6).

Repayment: lock loan -> bill to value date -> apply held unapplied funds -> waterfall -> allocations, ledger, receipt,
journal in one transaction (BR-PAY-001). Reversal: request -> approval by another user -> later payments re-allocated.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.hardening import payment_limit
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, forbidden, not_found, unprocessable
from app.models.auth import Branch, User
from app.models.borrowers import Borrower
from app.models.ledger import (
    BackdateApproval, CashierSession, Disbursement, LoanInstallment, LoanTransaction, Repayment, RepaymentAllocation,
    ReversalRequest,
)
from app.models.origination import CLOSED_LOAN_STATUSES, Loan
from app.schemas.common import ok
from app.services import charges as chg
from app.services import collections as coll
from app.services import comms
from app.services import lifecycle as lc
from app.services import servicing as svc
from app.services.common import assert_not_self_approval, get_system_settings, next_document_number, record_audit_log
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import cr, dr, get_period, post_journal, q2
from app.services.receipts import render_receipt

router = APIRouter(tags=["Repayments & Servicing"])
ZERO = Decimal("0.00")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive(dt: datetime) -> datetime:
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


async def after_payment(db, ctx: svc.Ctx, rep: Repayment, today: date) -> None:
    """Shared tail of every payment: penalties re-checked for backdated value dates, promises, closure, case, message."""
    if rep.value_date < today and ctx.bal.accrued_to and ctx.bal.accrued_to > rep.value_date:
        await chg.recalc_penalties(ctx, ctx.bal.accrued_to, f"Backdated payment {rep.receipt_no}")
    await coll.evaluate_promises(db, today, ctx.loan.id)
    closed = await lc.auto_close(ctx)
    if not closed:
        await coll.refresh_case(ctx, today)
    await comms.queue_event(db, ctx.loan, "PAYMENT_RECEIVED", f"receipt:{rep.id}",
                            {"amount": f"{rep.amount:,.2f}", "receipt_no": rep.receipt_no, "value_date": rep.value_date.strftime("%d/%m/%Y")})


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


async def _ctx(db, loan: Loan, user: CurrentUser) -> svc.Ctx:
    try:
        return await svc.load_ctx(db, loan, user.id)
    except Exception:
        raise conflict("LOAN_NOT_DISBURSED", "This loan has no disbursement yet", "កម្ចីនេះមិនទាន់បញ្ចេញប្រាក់")


# ============================================================================ servicing views (§6.13)
def _inst(i: LoanInstallment, as_of: date) -> dict:
    unpaid = {c: str(svc.unpaid(i, c)) for c in svc.ALLOC}
    total_unpaid = q2(sum((svc.unpaid(i, c) for c in svc.ALLOC), ZERO))
    scheduled = q2(i.principal + i.interest + i.fee + i.penalty)
    status = "PAID" if total_unpaid == 0 else ("OVERDUE" if i.due_date < as_of else ("DUE" if i.due_date == as_of else
                                               ("PARTIAL" if total_unpaid < scheduled else "PENDING")))
    if total_unpaid and total_unpaid < scheduled and i.due_date < as_of:
        status = "PARTIAL_OVERDUE"
    return {"no": i.no, "period_start": i.period_start.isoformat(), "due_date": i.due_date.isoformat(),
            "payment_due_date": i.payment_due_date.isoformat(), "principal": str(i.principal), "interest": str(i.interest),
            "fee": str(i.fee), "penalty": str(i.penalty), "principal_paid": str(i.principal_paid), "interest_paid": str(i.interest_paid),
            "fee_paid": str(i.fee_paid), "penalty_paid": str(i.penalty_paid), "interest_accrued": str(i.interest_accrued),
            "carried_interest": str(i.carried_interest),
            "billed": i.billed, "total": str(scheduled), "unpaid": unpaid, "total_unpaid": str(total_unpaid), "status": status,
            "days_overdue": max((as_of - i.due_date).days, 0) if total_unpaid and i.due_date < as_of else 0}


@router.get("/loans/{loan_id}/servicing")
async def servicing(loan_id: uuid.UUID, as_of: Optional[date] = None,
                    current_user: CurrentUser = Depends(require_permission("loans", "view")), db: AsyncSession = Depends(get_db)):
    """Balances (cache, or recomputed from the ledger when as_of is given), installments and actions."""
    loan = await _loan(db, loan_id, current_user)
    ctx = await _ctx(db, loan, current_user)
    today = date.today()
    can = current_user.has_permission
    actions = []
    if loan.status == "ACTIVE" and can("repayments", "create"):
        actions.append("record_repayment")
    if loan.status == "ACTIVE" and can("repayments", "approve"):
        actions.append("approve_backdate")
    return ok({"balances": await svc.balances_as_of(ctx, as_of) if as_of else svc.cache_view(ctx, today),
               "installments": [_inst(i, as_of or today) for i in ctx.insts], "schedule_version": ctx.bal.schedule_version,
               "actions": actions})


@router.get("/loans/{loan_id}/balances")
async def balances(loan_id: uuid.UUID, as_of: Optional[date] = None,
                   current_user: CurrentUser = Depends(require_permission("loans", "view")), db: AsyncSession = Depends(get_db)):
    """FR-LOAN-006: as-of balances recomputed from ledger rows."""
    loan = await _loan(db, loan_id, current_user)
    ctx = await _ctx(db, loan, current_user)
    return ok(await svc.balances_as_of(ctx, as_of or date.today()))


@router.get("/loans/{loan_id}/transactions")
async def transactions(loan_id: uuid.UUID, date_from: Optional[date] = None, date_to: Optional[date] = None,
                       current_user: CurrentUser = Depends(require_permission("loans", "view")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    stmt = select(LoanTransaction).where(LoanTransaction.loan_id == loan.id)
    if date_from:
        stmt = stmt.where(LoanTransaction.value_date >= date_from)
    if date_to:
        stmt = stmt.where(LoanTransaction.value_date <= date_to)
    rows = (await db.execute(stmt.order_by(LoanTransaction.seq))).scalars().all()
    reps = {r.id: r.receipt_no for r in (await db.execute(select(Repayment).where(Repayment.loan_id == loan.id))).scalars().all()}
    disbs = {d.id: d.reference for d in (await db.execute(select(Disbursement).where(Disbursement.loan_id == loan.id))).scalars().all()}
    names = await _names(db)
    from app.models.accounting import JournalEntry
    jids = {r.journal_id for r in rows if r.journal_id}
    jn = {j.id: j.number for j in (await db.execute(select(JournalEntry).where(JournalEntry.id.in_(jids)))).scalars().all()} if jids else {}
    return ok([{"id": str(r.id), "seq": r.seq, "txn_type": r.txn_type, "component": r.component, "amount": str(r.amount),
                "currency": r.currency, "value_date": r.value_date.isoformat(), "posting_date": r.posting_date.isoformat(),
                "installment_no": r.installment_no, "source_type": r.source_type,
                "source_ref": reps.get(r.source_id) or disbs.get(r.source_id), "reversal_of_id": str(r.reversal_of_id) if r.reversal_of_id else None,
                "journal": jn.get(r.journal_id), "note": r.note, "by": names.get(r.created_by)} for r in rows])


def _rep(r: Repayment, names: dict, loan: Optional[Loan] = None, borrower: Optional[Borrower] = None, extra: Optional[dict] = None) -> dict:
    out = {"id": str(r.id), "receipt_no": r.receipt_no, "loan_id": str(r.loan_id), "amount": str(r.amount), "currency": r.currency,
           "method": r.method, "value_date": r.value_date.isoformat(), "external_reference": r.external_reference,
           "payer_name": r.payer_name, "note": r.note, "status": r.status, "unapplied_amount": str(r.unapplied_amount),
           "cashier": names.get(r.created_by), "created_at": r.created_at.isoformat(), "print_count": r.print_count,
           "reversed_at": r.reversed_at.isoformat() if r.reversed_at else None, "balances_after": r.balances_after,
           "allocations": [{"installment_no": a.installment_no, "component": a.component, "amount": str(a.amount), "reversed": a.reversed}
                           for a in r.allocations],
           "account_no": loan.account_no if loan else None,
           "borrower_name_en": borrower.name_en if borrower else None, "borrower_name_km": borrower.name_km if borrower else None,
           "borrower_code": borrower.customer_code if borrower else None, "kind": r.kind,
           "loan_status": loan.status if loan else None}
    if extra:
        out.update(extra)
    return out


@router.get("/loans/{loan_id}/repayments")
async def loan_repayments(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("repayments", "view")),
                          db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    rows = (await db.execute(select(Repayment).where(Repayment.loan_id == loan.id).options(selectinload(Repayment.allocations))
                             .order_by(Repayment.value_date.desc(), Repayment.created_at.desc()))).scalars().all()
    names = await _names(db)
    pend = {r.repayment_id for r in (await db.execute(select(ReversalRequest).where(ReversalRequest.loan_id == loan.id,
                                                                                    ReversalRequest.status == "PENDING"))).scalars().all()}
    return ok([_rep(r, names, extra={"reversal_pending": r.id in pend}) for r in rows])


# ============================================================================ record repayment (FR-PAY-001..008)
class RepaymentIn(BaseModel):
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    method: Literal["CASH", "BANK_TRANSFER", "WALLET"]
    value_date: date
    external_reference: Optional[str] = Field(None, max_length=80)
    payer_name: Optional[str] = Field(None, max_length=160)
    note: Optional[str] = Field(None, max_length=1000)
    backdate_approval_id: Optional[uuid.UUID] = None


class PreviewIn(BaseModel):
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    value_date: Optional[date] = None


async def _backdate_window(db) -> int:
    s = await get_system_settings(db)
    return int(((s.extra or {}).get("repayments") or {}).get("backdate_days", 3))


@router.post("/loans/{loan_id}/repayments/preview")
async def preview(loan_id: uuid.UUID, payload: PreviewIn, current_user: CurrentUser = Depends(require_permission("repayments", "view")),
                  db: AsyncSession = Depends(get_db)):
    """Allocation preview (PG-14); nothing is saved."""
    loan = await _loan(db, loan_id, current_user)
    ctx = await _ctx(db, loan, current_user)
    vd = payload.value_date or date.today()
    try:
        await svc.bill_due(ctx, vd)
        plan, left = svc.allocate(ctx, payload.amount, vd)
        held = ctx.bal.unapplied
        due = svc.total_due(ctx, vd)
        out = {"value_date": vd.isoformat(), "amount": str(q2(payload.amount)), "total_due": str(due), "unapplied_held": str(held),
               "allocations": [{"installment_no": n, "component": c, "amount": str(a)} for n, c, a in plan],
               "unapplied": str(left), "backdate_window_days": await _backdate_window(db),
               "needs_backdate_approval": (date.today() - vd).days > await _backdate_window(db)}
    finally:
        await db.rollback()
    return ok(out)


@router.post("/loans/{loan_id}/repayments", status_code=201, dependencies=[Depends(payment_limit)])
async def record_repayment(loan_id: uuid.UUID, payload: RepaymentIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("repayments", "create")),
                           db: AsyncSession = Depends(get_db)):
    body = {"loan_id": str(loan_id), **payload.model_dump(mode="json")}
    async with svc.loan_lock(loan_id):  # FR-PAY-012 / AT-PAY-03
        stored = await idem_lookup(db, request, current_user, "repayment.create", body)
        if stored is not None:
            return stored
        loan = await _loan(db, loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        if loan.status in CLOSED_LOAN_STATUSES:
            raise conflict("LOAN_CLOSED", "Closed loans accept no ordinary transactions", "កម្ចីបិទហើយមិនទទួលប្រតិបត្តិការ")
        if loan.status != "ACTIVE":
            raise conflict("INVALID_STATE", "Repayments are recorded only on active loans", "អាចកត់ត្រាការសងបានតែលើកម្ចីសកម្ម")
        ctx = await _ctx(db, loan, current_user)
        today = date.today()
        vd = payload.value_date
        if vd > today:
            raise unprocessable("VALIDATION_FAILED", "Payment date cannot be in the future", "ថ្ងៃបង់មិនអាចនៅថ្ងៃអនាគត",
                                [{"field": "value_date", "code": "FUTURE"}])
        if ctx.bal.activated_on and vd < ctx.bal.activated_on:
            raise unprocessable("VALIDATION_FAILED", "Payment date is before the disbursement date", "ថ្ងៃបង់មុនថ្ងៃបញ្ចេញប្រាក់",
                                [{"field": "value_date", "code": "BEFORE_DISBURSEMENT"}])
        if loan.currency == "KHR" and payload.amount != payload.amount.to_integral_value():
            raise unprocessable("VALIDATION_FAILED", "KHR amounts have no decimals", "ប្រាក់រៀលមិនមានខ្ទង់ទសភាគ")
        approval = None
        window = await _backdate_window(db)
        if (today - vd).days > window:  # FR-PAY-009 / BR-PAY-005
            if payload.backdate_approval_id:
                approval = (await db.execute(select(BackdateApproval).where(BackdateApproval.id == payload.backdate_approval_id))).scalar_one_or_none()
            if not approval or approval.loan_id != loan.id or approval.value_date != vd or approval.used_by_repayment_id \
                    or approval.valid_until < today:
                raise AppException(403, "BACKDATE_APPROVAL_REQUIRED",
                                   f"Payments dated more than {window} days back need a manager's approval",
                                   f"ការបង់ថយក្រោយលើស {window} ថ្ងៃ ត្រូវការការអនុម័តពីប្រធាន")
        if (await get_period(db, vd)).status != "OPEN":
            raise conflict("PERIOD_CLOSED", "The accounting period of this date is closed", "គ្រាគណនេយ្យនៃថ្ងៃនេះបានបិទ")
        if payload.method != "CASH":
            if not payload.external_reference:
                raise unprocessable("VALIDATION_FAILED", "A reference is required for transfers and wallet payments",
                                    "ត្រូវការលេខយោងសម្រាប់ការផ្ទេរ", [{"field": "external_reference", "code": "REQUIRED"}])
        if payload.external_reference:  # FR-PAY-008: unique per channel
            dup = (await db.execute(select(Repayment).where(Repayment.method == payload.method,
                                                            Repayment.external_reference == payload.external_reference,
                                                            Repayment.status != "REVERSED"))).scalars().first()
            if dup:
                raise conflict("DUPLICATE_REFERENCE", f"Reference {payload.external_reference} was already used by receipt {dup.receipt_no}",
                               "លេខយោងនេះត្រូវបានប្រើរួច", {"receipt_no": dup.receipt_no})
        session = None
        if payload.method == "CASH":
            from app.api.v1.disbursements import open_session, session_required
            session = await open_session(db, current_user, loan.currency)
            if not session:
                raise session_required(loan.currency)
        await svc.bill_due(ctx, vd)
        await chg.recalc_penalties(ctx, vd, "Payment")  # penalty to the value date first (FR-PEN-002, AT-PEN-01)
        await svc.apply_unapplied(ctx, vd)
        rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                        amount=q2(payload.amount), currency=loan.currency, method=payload.method, value_date=vd,
                        external_reference=payload.external_reference, payer_name=payload.payer_name, note=payload.note,
                        status="COMPLETED", cashier_session_id=session.id if session else None,
                        backdate_approval_id=approval.id if approval else None, created_by=current_user.id)
        db.add(rep)
        await db.flush()
        await db.refresh(rep, attribute_names=["allocations"])
        version = await lc.product_version(db, loan) if ctx.bal.waterfall.get("advance") == "PREPAY_PRINCIPAL" else None
        await svc.apply_payment(ctx, rep)
        advance = None
        if version is not None and not approval and rep.unapplied_amount > 0:  # FR-PAY-005 product rule PREPAY_PRINCIPAL
            advance = await lc.advance_to_principal(ctx, rep, version)
        if approval:
            approval.used_by_repayment_id = rep.id
        await db.flush()
        await after_payment(db, ctx, rep, today)
        rep.balances_after = svc.cache_view(ctx, today)
        await _audit(db, request, current_user, "RECORD", "Repayment", rep.id, None,
                     {"receipt_no": rep.receipt_no, "loan": loan.account_no, "amount": str(rep.amount), "method": rep.method,
                      "value_date": vd.isoformat(), "unapplied": str(rep.unapplied_amount),
                      "backdate_approval": str(approval.id) if approval else None, "advance": advance})
        b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one_or_none()
        resp = ok({**_rep(rep, await _names(db), loan, b), "advance": advance})
        await idem_save(db, request, current_user, "repayment.create", body, resp)
        await db.commit()
        return resp


@router.get("/repayments")
async def list_repayments(q: Optional[str] = None, status: Optional[str] = None, method: Optional[str] = None,
                          date_from: Optional[date] = None, date_to: Optional[date] = None, session_id: Optional[uuid.UUID] = None,
                          page: int = 1, page_size: int = 25,
                          current_user: CurrentUser = Depends(require_permission("repayments", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(Repayment, Loan, Borrower).join(Loan, Loan.id == Repayment.loan_id).join(Borrower, Borrower.id == Loan.borrower_id) \
        .where(Repayment.method != "UNAPPLIED").options(selectinload(Repayment.allocations))
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Repayment.branch_id == scope)
    if status:
        stmt = stmt.where(Repayment.status.in_(status.split(",")))
    if method:
        stmt = stmt.where(Repayment.method == method)
    if date_from:
        stmt = stmt.where(Repayment.value_date >= date_from)
    if date_to:
        stmt = stmt.where(Repayment.value_date <= date_to)
    if session_id:
        stmt = stmt.where(Repayment.cashier_session_id == session_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Repayment.receipt_no.ilike(like), Repayment.external_reference.ilike(like), Loan.account_no.ilike(like),
                              Borrower.name_en.ilike(like), Borrower.name_km.ilike(like), Borrower.customer_code.ilike(like)))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    rows = (await db.execute(stmt.order_by(Repayment.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).all()
    names = await _names(db)
    return ok([_rep(r, names, l, b) for r, l, b in rows], page=page, page_size=page_size, total=total)


async def _repayment(db, rid: uuid.UUID, user: CurrentUser) -> Repayment:
    r = (await db.execute(select(Repayment).where(Repayment.id == rid).options(selectinload(Repayment.allocations)))).scalar_one_or_none()
    if not r:
        raise not_found("Repayment")
    ensure_in_scope(user, r.branch_id, "Repayment")
    return r


@router.get("/repayments/{rid}")
async def get_repayment(rid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("repayments", "view")),
                        db: AsyncSession = Depends(get_db)):
    r = await _repayment(db, rid, current_user)
    loan = (await db.execute(select(Loan).where(Loan.id == r.loan_id))).scalar_one()
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one_or_none()
    reqs = (await db.execute(select(ReversalRequest).where(ReversalRequest.repayment_id == r.id).order_by(ReversalRequest.created_at))).scalars().all()
    names = await _names(db)
    return ok(_rep(r, names, loan, b, {"reversal_requests": [_rr(x, names) for x in reqs]}))


@router.get("/repayments/{rid}/receipt")
async def receipt(rid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("repayments", "view")),
                  db: AsyncSession = Depends(get_db)):
    """PG-15: the first print is the original; every later print is marked COPY (print logged)."""
    r = await _repayment(db, rid, current_user)
    if r.method == "UNAPPLIED":
        raise not_found("Receipt")
    loan = (await db.execute(select(Loan).where(Loan.id == r.loan_id))).scalar_one()
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    br = (await db.execute(select(Branch).where(Branch.id == loan.branch_id))).scalar_one_or_none()
    s = await get_system_settings(db)
    names = await _names(db)
    r.print_count += 1
    data = {"company_name": s.org_name_en, "branch_name": br.name_en if br else "", "receipt_no": r.receipt_no,
            "value_date": r.value_date.isoformat(), "borrower_name": b.name_en, "borrower_name_km": b.name_km,
            "customer_code": b.customer_code, "account_no": loan.account_no, "method": r.method,
            "external_reference": r.external_reference, "amount": str(r.amount), "currency": r.currency, "status": r.status,
            "allocations": [{"installment_no": a.installment_no, "component": a.component, "amount": str(a.amount)}
                            for a in r.allocations if (not a.reversed) == (r.status == "COMPLETED")][:40],
            "balances_after": r.balances_after, "cashier": names.get(r.created_by) or "",
            "printed_at": _now().strftime("%d/%m/%Y %H:%M UTC"), "print_no": r.print_count}
    pdf = render_receipt(data, copy=r.print_count > 1)
    await _audit(db, request, current_user, "PRINT_RECEIPT", "Repayment", r.id, None, {"print_no": r.print_count})
    await db.commit()
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{r.receipt_no}{"-COPY" if r.print_count > 1 else ""}.pdf"'})


# ============================================================================ reversal (FR-PAY-010, WF-09)
def _rr(x: ReversalRequest, names: dict) -> dict:
    return {"id": str(x.id), "repayment_id": str(x.repayment_id), "loan_id": str(x.loan_id), "reason_code": x.reason_code,
            "reason": x.reason, "status": x.status, "requested_by": names.get(x.created_by), "requested_at": x.created_at.isoformat(),
            "decided_by": names.get(x.decided_by), "decided_at": x.decided_at.isoformat() if x.decided_at else None,
            "decision_note": x.decision_note}


class ReversalIn(BaseModel):
    reason_code: Literal["WRONG_LOAN", "WRONG_AMOUNT", "RETURNED", "DUPLICATE", "OTHER"]
    reason: str = Field(..., min_length=3, max_length=1000)


class NoteIn(BaseModel):
    comment: Optional[str] = Field(None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


@router.post("/repayments/{rid}/reversal-requests", status_code=201)
async def request_reversal(rid: uuid.UUID, payload: ReversalIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("repayments", "reverse")),
                           db: AsyncSession = Depends(get_db)):
    r = await _repayment(db, rid, current_user)
    if r.status != "COMPLETED" or r.method == "UNAPPLIED":
        raise conflict("INVALID_STATE", "Only a completed repayment can be reversed", "អាចបង្វិលបានតែការសងដែលបានបញ្ចប់")
    if (await db.execute(select(ReversalRequest).where(ReversalRequest.repayment_id == r.id, ReversalRequest.status == "PENDING"))).scalars().first():
        raise conflict("REVERSAL_PENDING", "A reversal request is already waiting for approval", "មានសំណើបង្វិលកំពុងរង់ចាំ")
    x = ReversalRequest(repayment_id=r.id, loan_id=r.loan_id, reason_code=payload.reason_code, reason=payload.reason,
                        status="PENDING", created_by=current_user.id)
    db.add(x)
    await db.flush()
    await _audit(db, request, current_user, "REQUEST_REVERSAL", "Repayment", r.id, None,
                 {"receipt_no": r.receipt_no, "reason_code": payload.reason_code}, payload.reason)
    await db.commit()
    return ok(_rr(x, await _names(db)))


@router.get("/reversal-requests")
async def list_reversal_requests(status: Optional[str] = "PENDING",
                                 current_user: CurrentUser = Depends(require_permission("repayments", "view")),
                                 db: AsyncSession = Depends(get_db)):
    stmt = select(ReversalRequest, Repayment, Loan).join(Repayment, Repayment.id == ReversalRequest.repayment_id) \
        .join(Loan, Loan.id == ReversalRequest.loan_id)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Loan.branch_id == scope)
    if status:
        stmt = stmt.where(ReversalRequest.status.in_(status.split(",")))
    rows = (await db.execute(stmt.order_by(ReversalRequest.created_at.desc()).limit(200))).all()
    names = await _names(db)
    can_approve = current_user.has_permission("repayments", "approve")
    return ok([{**_rr(x, names), "receipt_no": r.receipt_no, "amount": str(r.amount), "currency": r.currency,
                "value_date": r.value_date.isoformat(), "method": r.method, "account_no": l.account_no, "cashier": names.get(r.created_by),
                "can_decide": can_approve and x.status == "PENDING" and x.created_by != current_user.id} for x, r, l in rows])


@router.post("/reversal-requests/{xid}/approve")
async def approve_reversal(xid: uuid.UUID, payload: NoteIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("repayments", "approve")),
                           db: AsyncSession = Depends(get_db)):
    """AT-PAY-04: the original stays (Reversed), allocations and journal are mirrored, later payments re-allocated."""
    x0 = (await db.execute(select(ReversalRequest).where(ReversalRequest.id == xid))).scalar_one_or_none()
    if not x0:
        raise not_found("Reversal request")
    body = {"reversal_request_id": str(xid), **payload.model_dump(mode="json")}
    async with svc.loan_lock(x0.loan_id):
        stored = await idem_lookup(db, request, current_user, "repayment.reverse", body)
        if stored is not None:
            return stored
        loan = await _loan(db, x0.loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        x = (await db.execute(select(ReversalRequest).where(ReversalRequest.id == xid))).scalar_one()
        if x.status != "PENDING":
            raise conflict("INVALID_STATE", f"Request is {x.status}", "សំណើនេះបានសម្រេចរួច")
        assert_not_self_approval(x.created_by, current_user.id)
        r = await _repayment(db, x.repayment_id, current_user)
        if r.status != "COMPLETED":
            raise conflict("INVALID_STATE", "The repayment is already reversed", "ការសងនេះបានបង្វិលរួច")
        from app.services import authority
        from app.services.origination import usd_equivalent
        await authority.check(db, current_user, "REVERSAL", await usd_equivalent(db, Decimal(r.amount), r.currency), "USD",
                              "The payment")  # FR-AUTH-006
        ctx = await _ctx(db, loan, current_user)
        if loan.status == "WRITTEN_OFF" and r.kind != "RECOVERY":
            raise conflict("LOAN_WRITTEN_OFF", "Payments made before the write-off cannot be reversed automatically; use a manual journal",
                           "ការបង់មុនការលុបចោល មិនអាចបង្វិលដោយស្វ័យប្រវត្តិ")
        if r.kind == "RECOVERY":
            redone = await svc.reverse_repayment(ctx, r, f"{x.reason_code}: {x.reason}")
            reopened = False
        since = min((i.created_at for i in ctx.insts), default=None)
        if r.kind == "RECOVERY":
            pass
        elif r.kind == "PREPAYMENT" or (since and r.created_at and _naive(r.created_at) < _naive(since)):
            raise conflict("SCHEDULE_CHANGED", "This payment was made before the current schedule version; correct it with a manual adjustment",
                           "ការបង់នេះធ្វើមុនការកែតារាងបច្ចុប្បន្ន មិនអាចបង្វិលដោយស្វ័យប្រវត្តិ")
        if r.kind != "RECOVERY":
            redone = await svc.reverse_repayment(ctx, r, f"{x.reason_code}: {x.reason}")
            await chg.recalc_penalties(ctx, max(date.today(), ctx.bal.accrued_to or date.today()), f"Reversal of {r.receipt_no}")  # FR-PEN-008
            reopened = await lc.reopen_if_owing(ctx, f"reversal of {r.receipt_no}")  # FR-CLS-008
        if ctx.loan.status == "ACTIVE":
            await coll.refresh_case(ctx, date.today())
        x.status, x.decided_by, x.decided_at, x.decision_note = "APPROVED", current_user.id, _now(), payload.comment
        await db.flush()
        await _audit(db, request, current_user, "REVERSE", "Repayment", r.id, {"status": "COMPLETED"},
                     {"status": "REVERSED", "reallocated": redone, "dpd_after": svc.dpd(ctx.insts, date.today(), tolerance=ctx.tolerance),
                      "loan_reopened": reopened}, x.reason)
        names = await _names(db)
        resp = ok({**_rr(x, names), "receipt_no": r.receipt_no, "reallocated": redone, "balances": svc.cache_view(ctx)})
        await idem_save(db, request, current_user, "repayment.reverse", body, resp)
        await db.commit()
        return resp


@router.post("/reversal-requests/{xid}/reject")
async def reject_reversal(xid: uuid.UUID, payload: ReasonIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("repayments", "approve")),
                          db: AsyncSession = Depends(get_db)):
    x = (await db.execute(select(ReversalRequest).where(ReversalRequest.id == xid))).scalar_one_or_none()
    if not x:
        raise not_found("Reversal request")
    await _loan(db, x.loan_id, current_user)
    if x.status != "PENDING":
        raise conflict("INVALID_STATE", f"Request is {x.status}", "សំណើនេះបានសម្រេចរួច")
    assert_not_self_approval(x.created_by, current_user.id)
    x.status, x.decided_by, x.decided_at, x.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT_REVERSAL", "Repayment", x.repayment_id, None, None, payload.reason)
    await db.commit()
    return ok(_rr(x, await _names(db)))


# ============================================================================ backdating approval (FR-PAY-009)
class BackdateIn(BaseModel):
    value_date: date
    reason: str = Field(..., min_length=3, max_length=1000)


@router.post("/loans/{loan_id}/backdate-approvals", status_code=201)
async def approve_backdate(loan_id: uuid.UUID, payload: BackdateIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("repayments", "approve")),
                           db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    if payload.value_date > date.today():
        raise unprocessable("VALIDATION_FAILED", "The date cannot be in the future", "ថ្ងៃមិនអាចនៅអនាគត")
    a = BackdateApproval(loan_id=loan.id, value_date=payload.value_date, reason=payload.reason,
                         valid_until=date.today() + timedelta(days=1), created_by=current_user.id)
    db.add(a)
    await db.flush()
    await _audit(db, request, current_user, "APPROVE_BACKDATE", "Loan", loan.id, None,
                 {"value_date": payload.value_date.isoformat(), "approval_id": str(a.id)}, payload.reason)
    await db.commit()
    return ok(_bd(a, await _names(db)))


def _bd(a: BackdateApproval, names: dict) -> dict:
    return {"id": str(a.id), "loan_id": str(a.loan_id), "value_date": a.value_date.isoformat(), "reason": a.reason,
            "valid_until": a.valid_until.isoformat(), "used": a.used_by_repayment_id is not None,
            "approved_by": names.get(a.created_by), "created_at": a.created_at.isoformat()}


@router.get("/loans/{loan_id}/backdate-approvals")
async def list_backdates(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("repayments", "view")),
                         db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    rows = (await db.execute(select(BackdateApproval).where(BackdateApproval.loan_id == loan.id)
                             .order_by(BackdateApproval.created_at.desc()))).scalars().all()
    names = await _names(db)
    return ok([_bd(a, names) for a in rows])


# ============================================================================ cashier sessions (§12.6, FR-PAY-013)
class OpenIn(BaseModel):
    currency: Literal["USD", "KHR"]
    opening_float: Decimal = Field(..., ge=0, max_digits=18, decimal_places=2)


class CloseIn(BaseModel):
    counted: Decimal = Field(..., ge=0, max_digits=18, decimal_places=2)
    denominations: Optional[dict] = None
    note: Optional[str] = Field(None, max_length=1000)


async def _session_totals(db, s: CashierSession) -> dict:
    cash_in = (await db.execute(select(func.coalesce(func.sum(Repayment.amount), 0)).where(
        Repayment.cashier_session_id == s.id, Repayment.status != "REVERSED"))).scalar_one()
    count_in = (await db.execute(select(func.count()).select_from(Repayment).where(Repayment.cashier_session_id == s.id))).scalar_one()
    cash_out = (await db.execute(select(func.coalesce(func.sum(Disbursement.net_amount), 0)).where(
        Disbursement.cashier_session_id == s.id, Disbursement.status == "CONFIRMED"))).scalar_one()
    count_out = (await db.execute(select(func.count()).select_from(Disbursement).where(Disbursement.cashier_session_id == s.id))).scalar_one()
    expected = q2(s.opening_float + q2(cash_in) - q2(cash_out))
    return {"cash_in": str(q2(cash_in)), "cash_out": str(q2(cash_out)), "repayments": count_in, "disbursements": count_out,
            "expected_now": str(expected)}


def _sess(s: CashierSession, names: dict, totals: dict, user: Optional[CurrentUser] = None) -> dict:
    acts = []
    if user:
        if s.status == "OPEN" and s.user_id == user.id and user.has_permission("cashier", "process"):
            acts.append("close")
        if s.status == "PENDING_REVIEW" and user.has_permission("cashier", "approve") and s.user_id != user.id:
            acts.append("review")
    return {"id": str(s.id), "reference": s.reference, "cashier": names.get(s.user_id), "user_id": str(s.user_id),
            "currency": s.currency, "business_date": s.business_date.isoformat(), "status": s.status,
            "opening_float": str(s.opening_float), "counted": str(s.counted) if s.counted is not None else None,
            "expected": str(s.expected) if s.expected is not None else None, "variance": str(s.variance) if s.variance is not None else None,
            "denominations": s.denominations, "closed_at": s.closed_at.isoformat() if s.closed_at else None, "close_note": s.close_note,
            "reviewed_by": names.get(s.reviewed_by), "review_note": s.review_note, "opened_at": s.created_at.isoformat(),
            **totals, "actions": acts}


@router.get("/cashier-sessions")
async def list_sessions(status: Optional[str] = None, mine: bool = False,
                        current_user: CurrentUser = Depends(require_permission("cashier", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(CashierSession)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(CashierSession.branch_id == scope)
    if mine or not (current_user.has_permission("cashier", "approve")):
        stmt = stmt.where(CashierSession.user_id == current_user.id)
    if status:
        stmt = stmt.where(CashierSession.status.in_(status.split(",")))
    rows = (await db.execute(stmt.order_by(CashierSession.created_at.desc()).limit(200))).scalars().all()
    names = await _names(db)
    return ok([_sess(s, names, await _session_totals(db, s), current_user) for s in rows])


@router.get("/cashier-sessions/current")
async def current_sessions(current_user: CurrentUser = Depends(require_permission("cashier", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(CashierSession).where(CashierSession.user_id == current_user.id,
                                                          CashierSession.status == "OPEN"))).scalars().all()
    names = await _names(db)
    return ok([_sess(s, names, await _session_totals(db, s), current_user) for s in rows])


@router.post("/cashier-sessions", status_code=201)
async def open_cashier_session(payload: OpenIn, request: Request,
                               current_user: CurrentUser = Depends(require_permission("cashier", "create")),
                               db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(CashierSession).where(CashierSession.user_id == current_user.id, CashierSession.currency == payload.currency,
                                                      CashierSession.status == "OPEN"))).scalars().first():
        raise conflict("SESSION_ALREADY_OPEN", f"You already have an open {payload.currency} session", "អ្នកមានវគ្គបើករួចហើយ")
    if not current_user.branch_id:
        raise unprocessable("VALIDATION_FAILED", "Your user has no branch", "អ្នកប្រើមិនមានសាខា")
    s = CashierSession(reference=await next_document_number(db, "CASHIER_SESSION", "CS"), user_id=current_user.id,
                       branch_id=current_user.branch_id, currency=payload.currency, business_date=date.today(), status="OPEN",
                       opening_float=q2(payload.opening_float), created_by=current_user.id)
    db.add(s)
    await db.flush()
    await _audit(db, request, current_user, "OPEN", "CashierSession", s.id, None,
                 {"currency": s.currency, "opening_float": str(s.opening_float)})
    await db.commit()
    return ok(_sess(s, await _names(db), await _session_totals(db, s), current_user))


@router.post("/cashier-sessions/{sid}/close")
async def close_session(sid: uuid.UUID, payload: CloseIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("cashier", "process")),
                        db: AsyncSession = Depends(get_db)):
    s = (await db.execute(select(CashierSession).where(CashierSession.id == sid))).scalar_one_or_none()
    if not s or s.user_id != current_user.id:
        raise not_found("Cashier session")
    if s.status != "OPEN":
        raise conflict("INVALID_STATE", "Session is not open", "វគ្គមិនបើក")
    totals = await _session_totals(db, s)
    s.expected = Decimal(totals["expected_now"])
    s.counted = q2(payload.counted)
    s.variance = q2(s.counted - s.expected)
    s.denominations, s.close_note, s.closed_at = payload.denominations, payload.note, _now()
    s.status = "CLOSED" if s.variance == 0 else "PENDING_REVIEW"
    await _audit(db, request, current_user, "CLOSE", "CashierSession", s.id, {"status": "OPEN"},
                 {"status": s.status, "expected": str(s.expected), "counted": str(s.counted), "variance": str(s.variance)})
    await db.commit()
    return ok(_sess(s, await _names(db), totals, current_user))


@router.post("/cashier-sessions/{sid}/review")
async def review_session(sid: uuid.UUID, payload: NoteIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("cashier", "approve")),
                         db: AsyncSession = Depends(get_db)):
    """§12.6: variances are posted to cash over / short after review by another user."""
    s = (await db.execute(select(CashierSession).where(CashierSession.id == sid))).scalar_one_or_none()
    if not s:
        raise not_found("Cashier session")
    ensure_in_scope(current_user, s.branch_id, "Cashier session")
    if s.status != "PENDING_REVIEW":
        raise conflict("INVALID_STATE", "Only sessions with a variance wait for review", "មានតែវគ្គដែលមានគម្លាតទើបត្រូវពិនិត្យ")
    assert_not_self_approval(s.user_id, current_user.id)
    v = q2(s.variance or 0)
    lines = [dr("CASH", v), cr("CASH_OVER_SHORT", v)] if v > 0 else [dr("CASH_OVER_SHORT", -v), cr("CASH", -v)]
    j = await post_journal(db, user_id=current_user.id, value_date=s.business_date, currency=s.currency, source_type="CASH_VARIANCE",
                           source_id=s.id, branch_id=s.branch_id, description=f"Cash {'over' if v > 0 else 'short'} {s.reference}",
                           lines=lines)
    s.status, s.reviewed_by, s.reviewed_at, s.review_note = "CLOSED", current_user.id, _now(), payload.comment
    s.variance_journal_id = j.id if j else None
    await _audit(db, request, current_user, "REVIEW", "CashierSession", s.id, {"status": "PENDING_REVIEW"},
                 {"status": "CLOSED", "journal": j.number if j else None}, payload.comment)
    await db.commit()
    return ok(_sess(s, await _names(db), await _session_totals(db, s), current_user))
