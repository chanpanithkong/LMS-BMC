"""CLS (§6.16, WF-12), RST (§6.14, WF-11) and refunds (FR-PAY-011): settlement quotes and early settlement, partial
prepayment, closure and closure letter, refunds of unapplied credit, loan modifications and schedule versions."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.hardening import payment_limit
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, forbidden, not_found, unprocessable
from app.models.auth import User
from app.models.borrowers import Borrower
from app.models.ledger import LoanInstallment, LoanBalance, Repayment, RepaymentAllocation
from app.models.origination import Loan
from app.models.servicing import (
    EXECUTABLE_TYPES, MODIFICATION_TRANSITIONS, LoanModification, Refund, SettlementQuote,
)
from app.schemas.common import ok
from app.services import lifecycle as lc
from app.services import servicing as svc
from app.services.common import assert_not_self_approval, assert_transition, get_system_settings, next_document_number, record_audit_log
from app.services.export_service import render_document_pdf
from app.services.idempotency import idem_lookup, idem_save
from app.services.origination import usd_equivalent
from app.services.posting import cr, dr, get_period, q2

router = APIRouter(tags=["Settlement, closure & modifications"])
ZERO = Decimal("0.00")
Method = Literal["CASH", "BANK_TRANSFER", "WALLET"]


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


async def _ctx(db, loan: Loan, user: CurrentUser) -> svc.Ctx:
    try:
        return await svc.load_ctx(db, loan, user.id)
    except Exception:
        raise conflict("LOAN_NOT_DISBURSED", "This loan has no disbursement yet", "កម្ចីនេះមិនទាន់បញ្ចេញប្រាក់")


def _active(loan: Loan):
    if loan.status != "ACTIVE":
        raise conflict("INVALID_STATE", f"The loan is {loan.status}", "កម្ចីមិនស្ថិតក្នុងស្ថានភាពសកម្ម")


async def _cash_checks(db, user: CurrentUser, loan: Loan, method: str, vd: date, ref: Optional[str]):
    if vd > date.today():
        raise unprocessable("VALIDATION_FAILED", "The date cannot be in the future", "កាលបរិច្ឆេទមិនអាចនៅអនាគត")
    if (await get_period(db, vd)).status != "OPEN":
        raise conflict("PERIOD_CLOSED", "The accounting period of this date is closed", "គ្រាគណនេយ្យនៃថ្ងៃនេះបានបិទ")
    if method != "CASH" and not ref:
        raise unprocessable("VALIDATION_FAILED", "A reference is required for transfers and wallet payments", "ត្រូវការលេខយោង",
                            [{"field": "external_reference", "code": "REQUIRED"}])
    if method == "CASH":
        from app.api.v1.disbursements import open_session, session_required
        s = await open_session(db, user, loan.currency)
        if not s:
            raise session_required(loan.currency)
        return s
    return None


async def _pdf(db, title: str, subtitle: str, meta: list, headers: list, rows: list, totals: list, note: str) -> bytes:
    s = await get_system_settings(db)
    return render_document_pdf(title=title, subtitle=subtitle, org_name=s.org_name_en, org_info=f"{s.address} · {s.phone}",
                               meta_lines=meta, headers=headers, rows=rows, totals=totals, footer_note=note)


def _pdf_response(data: bytes, name: str) -> Response:
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# ============================================================================ settlement quotes (FR-CLS-001..003)
class QuoteIn(BaseModel):
    quote_date: date
    treatment: Optional[Literal["ACCRUED_TO_DATE", "FULL_PERIOD"]] = None


def _sq(q: SettlementQuote, names: dict) -> dict:
    return {"id": str(q.id), "number": q.number, "loan_id": str(q.loan_id), "quote_date": q.quote_date.isoformat(),
            "valid_until": q.valid_until.isoformat(), "treatment": q.treatment, "components": q.components, "total": str(q.total),
            "currency": q.currency, "status": q.status, "created_by": names.get(q.created_by), "created_at": q.created_at.isoformat()}


async def _quote(db, loan: Loan, user: CurrentUser, on: date, treatment: Optional[str]) -> dict:
    """Quote on a throw-away transaction (billing and penalties to the date are not saved)."""
    ctx = await _ctx(db, loan, user)
    if on < (ctx.bal.activated_on or on):
        raise unprocessable("VALIDATION_FAILED", "The quote date is before disbursement", "ថ្ងៃសម្រង់មុនថ្ងៃបញ្ចេញប្រាក់")
    try:
        return await lc.quote(ctx, on, await lc.product_version(db, loan), treatment)
    finally:
        await db.rollback()


@router.get("/loans/{loan_id}/settlement-quote")
async def preview_quote(loan_id: uuid.UUID, on: Optional[date] = None, treatment: Optional[str] = None,
                        current_user: CurrentUser = Depends(require_permission("settlements", "view")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    _active(loan)
    return ok(await _quote(db, loan, current_user, on or date.today(), treatment))


@router.post("/loans/{loan_id}/settlement-quotes", status_code=201)
async def create_quote(loan_id: uuid.UUID, payload: QuoteIn, request: Request,
                       current_user: CurrentUser = Depends(require_permission("settlements", "create")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    _active(loan)
    data = await _quote(db, loan, current_user, payload.quote_date, payload.treatment)
    loan = await _loan(db, loan_id, current_user)
    for old in (await db.execute(select(SettlementQuote).where(SettlementQuote.loan_id == loan.id, SettlementQuote.status == "ACTIVE"))).scalars().all():
        old.status = "SUPERSEDED"
    q = SettlementQuote(number=await next_document_number(db, "SETTLEMENT_QUOTE", "SQ"), loan_id=loan.id, quote_date=payload.quote_date,
                        valid_until=payload.quote_date, treatment=data["treatment"], components={**data["components"], "_basis": {
                            "period_start": data["period_start"], "day_count": data["day_count"], "fee_pct": data["fee_pct"]}},
                        total=Decimal(data["total"]), currency=loan.currency, status="ACTIVE", created_by=current_user.id)
    db.add(q)
    await db.flush()
    await _audit(db, request, current_user, "QUOTE", "SettlementQuote", q.id, None, {"number": q.number, "loan": loan.account_no,
                                                                                     "date": q.quote_date.isoformat(), "total": str(q.total)})
    await db.commit()
    return ok(_sq(q, await _names(db)))


@router.get("/loans/{loan_id}/settlement-quotes")
async def list_quotes(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("settlements", "view")),
                      db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    rows = (await db.execute(select(SettlementQuote).where(SettlementQuote.loan_id == loan.id).order_by(SettlementQuote.created_at.desc()))).scalars().all()
    names = await _names(db)
    today = date.today()
    out = []
    for q in rows:
        if q.status == "ACTIVE" and q.valid_until < today:
            q.status = "EXPIRED"
        out.append(_sq(q, names))
    await db.commit()
    return ok(out)


@router.get("/settlement-quotes/{qid}/pdf")
async def quote_pdf(qid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("settlements", "view")),
                    db: AsyncSession = Depends(get_db)):
    q = (await db.execute(select(SettlementQuote).where(SettlementQuote.id == qid))).scalar_one_or_none()
    if not q:
        raise not_found("Settlement quote")
    loan = await _loan(db, q.loan_id, current_user)
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    labels = {"principal": "Principal", "interest_due": "Interest due", "interest_current_period": "Interest for the current period",
              "fees": "Fees", "penalties": "Penalties", "early_settlement_fee": "Early settlement fee", "unapplied_credit": "Less: credit held"}
    rows = [[labels[k], f"{Decimal(v):,.2f}"] for k, v in q.components.items() if k in labels]
    data = await _pdf(db, "Settlement quotation", q.number, [("Loan", loan.account_no), ("Borrower", b.name_en),
                      ("Quote date", q.quote_date.strftime("%d/%m/%Y")), ("Valid until", q.valid_until.strftime("%d/%m/%Y")),
                      ("Interest treatment", q.treatment.replace("_", " ").title())], ["Component", f"Amount ({q.currency})"], rows,
                      [("Settlement amount", f"{q.total:,.2f} {q.currency}")],
                      "The amount is valid for payment on the quote date only. Interest accrues daily after it.")
    return _pdf_response(data, f"{q.number}.pdf")


class SettleIn(BaseModel):
    method: Method = "CASH"
    external_reference: Optional[str] = Field(default=None, max_length=80)
    payer_name: Optional[str] = Field(default=None, max_length=160)


@router.post("/settlement-quotes/{qid}/settle", dependencies=[Depends(payment_limit)])
async def settle(qid: uuid.UUID, payload: SettleIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("settlements", "create")), db: AsyncSession = Depends(get_db)):
    """FR-CLS-004/005: pay the quote on its date -> settlement installment, payment, Closed - early settlement."""
    if not current_user.has_permission("repayments", "create"):
        raise forbidden("Missing permission 'repayments.create'")
    q0 = (await db.execute(select(SettlementQuote).where(SettlementQuote.id == qid))).scalar_one_or_none()
    if not q0:
        raise not_found("Settlement quote")
    body = {"quote_id": str(qid), **payload.model_dump(mode="json")}
    async with svc.loan_lock(q0.loan_id):
        stored = await idem_lookup(db, request, current_user, "settlement.settle", body)
        if stored is not None:
            return stored
        loan = await _loan(db, q0.loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        q = (await db.execute(select(SettlementQuote).where(SettlementQuote.id == qid))).scalar_one()
        _active(loan)
        if q.status != "ACTIVE":
            raise conflict("QUOTE_NOT_ACTIVE", f"Quote {q.number} is {q.status}", "សម្រង់នេះមិនសកម្ម")
        today = date.today()
        if q.quote_date > today or q.valid_until < today:
            raise conflict("QUOTE_NOT_ACTIVE", "A quote is paid on its quote date; ask for a new quote", "សូមស្នើសម្រង់ថ្មី")
        session = await _cash_checks(db, current_user, loan, payload.method, q.quote_date, payload.external_reference)
        version = await lc.product_version(db, loan)
        ctx = await _ctx(db, loan, current_user)
        fresh = await lc.quote(ctx, q.quote_date, version, q.treatment)
        if Decimal(fresh["total"]) != q.total:
            q.status = "SUPERSEDED"
            await db.commit()
            raise conflict("QUOTE_OUTDATED", f"The settlement amount changed to {fresh['total']}; create a new quote",
                           "ចំនួនទូទាត់បានផ្លាស់ប្តូរ សូមបង្កើតសម្រង់ថ្មី", {"total": fresh["total"]})
        await lc.prepare_settlement(ctx, q.quote_date, fresh)
        await svc.apply_unapplied(ctx, q.quote_date)
        amount = q2(svc.total_due(ctx, q.quote_date))
        rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                        amount=amount, currency=loan.currency, method=payload.method, value_date=q.quote_date, kind="SETTLEMENT",
                        external_reference=payload.external_reference, payer_name=payload.payer_name, note=f"Early settlement {q.number}",
                        status="COMPLETED", cashier_session_id=session.id if session else None, created_by=current_user.id)
        db.add(rep)
        await db.flush()
        await db.refresh(rep, attribute_names=["allocations"])
        if amount > 0:
            await svc.apply_payment(ctx, rep)
        from app.api.v1.repayments import after_payment, _rep
        await after_payment(db, ctx, rep, today)
        rep.balances_after = svc.cache_view(ctx, today)
        q.status, q.repayment_id = "USED", rep.id
        await _audit(db, request, current_user, "SETTLE", "Loan", loan.id, {"status": "ACTIVE"},
                     {"status": loan.status, "quote": q.number, "receipt_no": rep.receipt_no, "amount": str(amount)})
        b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one_or_none()
        resp = ok(_rep(rep, await _names(db), loan, b))
        await idem_save(db, request, current_user, "settlement.settle", body, resp)
        await db.commit()
        return resp


# ============================================================================ partial prepayment (FR-CLS-004)
class PrepayIn(BaseModel):
    amount: Decimal = Field(gt=0)
    value_date: date
    option: Literal["REDUCE_TERM", "REDUCE_INSTALLMENT"] = "REDUCE_TERM"
    method: Method = "CASH"
    external_reference: Optional[str] = Field(default=None, max_length=80)
    payer_name: Optional[str] = None


def _rows(insts) -> list[dict]:
    return [{"no": i.no, "due_date": i.due_date.isoformat(), "principal": str(i.principal), "interest": str(i.interest),
             "fee": str(i.fee), "penalty": str(i.penalty), "total": str(q2(i.principal + i.interest + i.fee + i.penalty)),
             "paid": str(q2(i.principal_paid + i.interest_paid + i.fee_paid + i.penalty_paid)), "billed": i.billed,
             "carried_interest": str(i.carried_interest)} for i in insts]


@router.post("/loans/{loan_id}/prepayments/preview")
async def prepay_preview(loan_id: uuid.UUID, payload: PrepayIn, current_user: CurrentUser = Depends(require_permission("settlements", "view")),
                         db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    _active(loan)
    ctx = await _ctx(db, loan, current_user)
    try:
        await svc.bill_due(ctx, payload.value_date)
        await svc.apply_unapplied(ctx, payload.value_date)
        out = await lc.prepare_prepayment(ctx, payload.value_date, q2(payload.amount), payload.option, await lc.product_version(db, loan))
        out["schedule"] = _rows([i for i in ctx.insts if not i.billed])
    finally:
        await db.rollback()
    return ok(out)


@router.post("/loans/{loan_id}/prepayments", status_code=201, dependencies=[Depends(payment_limit)])
async def prepay(loan_id: uuid.UUID, payload: PrepayIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("settlements", "create")), db: AsyncSession = Depends(get_db)):
    """Partial prepayment of principal with a revised schedule (new version)."""
    if not current_user.has_permission("repayments", "create"):
        raise forbidden("Missing permission 'repayments.create'")
    body = {"loan_id": str(loan_id), **payload.model_dump(mode="json")}
    async with svc.loan_lock(loan_id):
        stored = await idem_lookup(db, request, current_user, "prepayment.create", body)
        if stored is not None:
            return stored
        loan = await _loan(db, loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        _active(loan)
        vd = payload.value_date
        session = await _cash_checks(db, current_user, loan, payload.method, vd, payload.external_reference)
        if (date.today() - vd).days > 3:
            raise unprocessable("VALIDATION_FAILED", "Backdated prepayments are not accepted", "មិនទទួលការបង់មុនថយក្រោយ")
        ctx = await _ctx(db, loan, current_user)
        await svc.bill_due(ctx, vd)
        await svc.apply_unapplied(ctx, vd)
        amount = q2(payload.amount)
        change = await lc.prepare_prepayment(ctx, vd, amount, payload.option, await lc.product_version(db, loan))
        rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                        amount=amount, currency=loan.currency, method=payload.method, value_date=vd, kind="PREPAYMENT",
                        external_reference=payload.external_reference, payer_name=payload.payer_name,
                        note=f"Partial prepayment ({payload.option.replace('_', ' ').lower()})", status="COMPLETED",
                        cashier_session_id=session.id if session else None, created_by=current_user.id)
        db.add(rep)
        await db.flush()
        await db.refresh(rep, attribute_names=["allocations"])
        j = await ctx.journal(vd, "REPAYMENT", rep.id, f"Prepayment {rep.receipt_no}", [dr(payload.method, amount), cr("LOAN_PRINCIPAL", amount)])
        ctx.txn("REPAYMENT_ALLOCATION", "PRINCIPAL", -amount, vd, "REPAYMENT", rep.id, journal_id=j.id if j else None, note="Prepayment")
        rep.allocations.append(RepaymentAllocation(installment_no=None, component="PRINCIPAL", amount=amount, created_by=current_user.id))
        rep.journal_id = j.id if j else None
        ctx.bal.amount_received = q2(ctx.bal.amount_received + amount)
        await db.flush()
        rep.balances_after = svc.cache_view(ctx, date.today())
        await _audit(db, request, current_user, "PREPAY", "Loan", loan.id, change["before"],
                     {**change["after"], "receipt_no": rep.receipt_no, "amount": str(amount), "option": payload.option,
                      "schedule_version": ctx.bal.schedule_version})
        from app.api.v1.repayments import _rep
        b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one_or_none()
        resp = ok(_rep(rep, await _names(db), loan, b, {"change": change}))
        await idem_save(db, request, current_user, "prepayment.create", body, resp)
        await db.commit()
        return resp


# ============================================================================ closure (FR-CLS-005..009)
class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.get("/loans/{loan_id}/closure-check")
async def closure_check(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("loans", "view")),
                        db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    ctx = await _ctx(db, loan, current_user)
    return ok({"status": loan.status, "can_close": loan.status == "ACTIVE" and not lc.owes_anything(ctx), "outstanding": lc.outstanding(ctx)})


@router.post("/loans/{loan_id}/close")
async def close(loan_id: uuid.UUID, payload: ReasonIn, request: Request,
                current_user: CurrentUser = Depends(require_permission("settlements", "process")), db: AsyncSession = Depends(get_db)):
    async with svc.loan_lock(loan_id):
        loan = await _loan(db, loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        _active(loan)
        ctx = await _ctx(db, loan, current_user)
        released = await lc.close_loan(ctx, "CLOSED_PAID", payload.reason)  # AT-CLS-02: 409 OUTSTANDING_OBLIGATIONS
        await _audit(db, request, current_user, "CLOSE", "Loan", loan.id, {"status": "ACTIVE"}, {"status": loan.status, **released}, payload.reason)
        await db.commit()
        return ok({"status": loan.status, "released": released})


@router.get("/loans/{loan_id}/closure-letter")
async def closure_letter(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("loans", "view")),
                         db: AsyncSession = Depends(get_db)):
    """FR-CLS-009: closure confirmation for the borrower."""
    loan = await _loan(db, loan_id, current_user)
    if loan.status not in ("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT"):
        raise conflict("INVALID_STATE", "The loan is not closed", "កម្ចីមិនទាន់បិទ")
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan.id))).scalar_one()
    from app.models.origination import LoanStatusHistory
    h = (await db.execute(select(LoanStatusHistory).where(LoanStatusHistory.loan_id == loan.id, LoanStatusHistory.to_status == loan.status)
                          .order_by(LoanStatusHistory.created_at.desc()))).scalars().first()
    closed_on = h.created_at.strftime("%d/%m/%Y") if h else ""
    data = await _pdf(db, "Loan closure confirmation", loan.account_no,
                      [("Borrower", f"{b.name_en} ({b.customer_code})"), ("Loan", loan.account_no), ("Closed on", closed_on),
                       ("Closure type", "Paid in full" if loan.status == "CLOSED_PAID" else "Early settlement")],
                      ["Item", f"Amount ({loan.currency})"],
                      [["Principal disbursed", f"{bal.principal_disbursed:,.2f}"], ["Total received", f"{bal.amount_received:,.2f}"],
                       ["Interest paid", f"{bal.interest_paid:,.2f}"], ["Outstanding", "0.00"]],
                      [("Credit held for refund", f"{bal.unapplied:,.2f}")],
                      "This confirms that the loan above has no outstanding obligation. Pledged collateral is released to its owner.")
    return _pdf_response(data, f"closure-{loan.account_no}.pdf")


# ============================================================================ refunds (FR-PAY-011)
class RefundIn(BaseModel):
    amount: Decimal = Field(gt=0)
    method: Method = "CASH"
    reason: str = Field(min_length=3, max_length=500)


class PayRefundIn(BaseModel):
    external_reference: Optional[str] = Field(default=None, max_length=80)


def _rf(r: Refund, names: dict, loan: Optional[Loan] = None, user: Optional[CurrentUser] = None) -> dict:
    out = {"id": str(r.id), "number": r.number, "loan_id": str(r.loan_id), "account_no": loan.account_no if loan else None,
           "amount": str(r.amount), "currency": r.currency, "method": r.method, "reason": r.reason, "status": r.status,
           "requested_by": names.get(r.created_by), "requested_at": r.created_at.isoformat(), "approved_by": names.get(r.approved_by),
           "decided_by": names.get(r.decided_by), "decision_note": r.decision_note, "external_reference": r.external_reference}
    if user:
        out["actions"] = [a for a, ok_ in (
            ("approve", r.status == "REQUESTED" and user.has_permission("settlements", "approve") and r.created_by != user.id),
            ("reject", r.status == "REQUESTED" and user.has_permission("settlements", "approve") and r.created_by != user.id),
            ("pay", r.status == "APPROVED" and user.has_permission("settlements", "process"))) if ok_]
    return out


@router.post("/loans/{loan_id}/refunds", status_code=201)
async def request_refund(loan_id: uuid.UUID, payload: RefundIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("settlements", "create")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    ctx = await _ctx(db, loan, current_user)
    pending = q2(Decimal(str((await db.execute(select(func.coalesce(func.sum(Refund.amount), 0)).where(
        Refund.loan_id == loan.id, Refund.status.in_(("REQUESTED", "APPROVED"))))).scalar_one())))
    if q2(payload.amount) > q2(ctx.bal.unapplied - pending):
        raise unprocessable("REFUND_EXCEEDS_CREDIT", f"Only {q2(ctx.bal.unapplied - pending)} {loan.currency} of unapplied credit is available",
                            "ចំនួនសងវិញលើសឥណទានដែលមាន")
    if loan.status == "ACTIVE" and svc.total_due(ctx, date.today()) > 0:
        raise conflict("AMOUNTS_DUE", "Credit must first settle amounts due", "ឥណទានត្រូវកាត់កងចំនួនដល់កំណត់ជាមុន")
    r = Refund(number=await next_document_number(db, "REFUND", "RF"), loan_id=loan.id, branch_id=loan.branch_id, amount=q2(payload.amount),
               currency=loan.currency, method=payload.method, reason=payload.reason, status="REQUESTED", created_by=current_user.id)
    db.add(r)
    await db.flush()
    await _audit(db, request, current_user, "REQUEST_REFUND", "Refund", r.id, None, {"number": r.number, "amount": str(r.amount)}, payload.reason)
    from app.api.v1.notifications import notify
    await notify(db, title=f"Refund to approve: {loan.account_no}", message=f"{r.amount} {r.currency}: {payload.reason}", severity="INFO",
                 href="/repayments?tab=refunds", role_code="BRMGR", entity_type="Refund", entity_id=str(r.id))
    await db.commit()
    return ok(_rf(r, await _names(db), loan, current_user))


@router.get("/refunds")
async def list_refunds(status: Optional[str] = None, loan_id: Optional[uuid.UUID] = None,
                       current_user: CurrentUser = Depends(require_permission("settlements", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(Refund, Loan).join(Loan, Loan.id == Refund.loan_id).order_by(Refund.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(Refund.status == status)
    if loan_id:
        stmt = stmt.where(Refund.loan_id == loan_id)
    if (s := branch_scope(current_user)) is not None:
        stmt = stmt.where(Refund.branch_id == s)
    names = await _names(db)
    return ok([_rf(r, names, l, current_user) for r, l in (await db.execute(stmt)).all()])


async def _refund(db, rid, user) -> Refund:
    r = (await db.execute(select(Refund).where(Refund.id == rid))).scalar_one_or_none()
    if not r:
        raise not_found("Refund")
    ensure_in_scope(user, r.branch_id, "Refund")
    return r


class NoteIn(BaseModel):
    comment: Optional[str] = Field(default=None, max_length=500)


@router.post("/refunds/{rid}/approve")
async def approve_refund(rid: uuid.UUID, payload: NoteIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("settlements", "approve")), db: AsyncSession = Depends(get_db)):
    r = await _refund(db, rid, current_user)
    if r.status != "REQUESTED":
        raise conflict("INVALID_STATE", f"Refund is {r.status}", "ស្ថានភាពមិនត្រឹមត្រូវ")
    assert_not_self_approval(r.created_by, current_user.id)
    r.status, r.approved_by, r.approved_at, r.decision_note = "APPROVED", current_user.id, _now(), payload.comment
    await _audit(db, request, current_user, "APPROVE", "Refund", r.id, {"status": "REQUESTED"}, {"status": "APPROVED"}, payload.comment)
    await db.commit()
    return ok(_rf(r, await _names(db), None, current_user))


@router.post("/refunds/{rid}/reject")
async def reject_refund(rid: uuid.UUID, payload: ReasonIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("settlements", "approve")), db: AsyncSession = Depends(get_db)):
    r = await _refund(db, rid, current_user)
    if r.status not in ("REQUESTED", "APPROVED"):
        raise conflict("INVALID_STATE", f"Refund is {r.status}", "ស្ថានភាពមិនត្រឹមត្រូវ")
    assert_not_self_approval(r.created_by, current_user.id)
    prev = r.status
    r.status, r.decided_by, r.decided_at, r.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT", "Refund", r.id, {"status": prev}, {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_rf(r, await _names(db), None, current_user))


@router.post("/refunds/{rid}/pay", dependencies=[Depends(payment_limit)])
async def pay_refund(rid: uuid.UUID, payload: PayRefundIn, request: Request,
                     current_user: CurrentUser = Depends(require_permission("settlements", "process")), db: AsyncSession = Depends(get_db)):
    r0 = await _refund(db, rid, current_user)
    async with svc.loan_lock(r0.loan_id):
        loan = await _loan(db, r0.loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        r = await _refund(db, rid, current_user)
        if r.status != "APPROVED":
            raise conflict("INVALID_STATE", f"Refund is {r.status}", "ការសងវិញមិនទាន់អនុម័ត")
        today = date.today()
        session = await _cash_checks(db, current_user, loan, r.method, today, payload.external_reference)
        ctx = await _ctx(db, loan, current_user)
        if r.amount > ctx.bal.unapplied:
            raise conflict("REFUND_EXCEEDS_CREDIT", "The credit held is lower than the refund", "ឥណទានតិចជាងចំនួនសងវិញ")
        j = await ctx.journal(today, "REFUND", r.id, f"Refund {r.number}", [dr("UNAPPLIED", r.amount), cr(r.method, r.amount)])
        ctx.txn("REFUND", "UNAPPLIED", -r.amount, today, "REFUND", r.id, journal_id=j.id if j else None, note=r.reason[:300])
        r.status, r.decided_by, r.decided_at, r.external_reference = "PAID", current_user.id, _now(), payload.external_reference
        r.cashier_session_id, r.journal_id = (session.id if session else None), (j.id if j else None)
        await _audit(db, request, current_user, "PAY", "Refund", r.id, {"status": "APPROVED"}, {"status": "PAID", "journal": j.number if j else None})
        await db.commit()
        return ok(_rf(r, await _names(db), loan, current_user))


# ============================================================================ modifications (WF-11, §6.14)
class ModIn(BaseModel):
    mod_type: Literal["RESCHEDULE", "EXTENSION", "RATE_AMENDMENT", "RESTRUCTURE", "REFINANCE"]
    reason: str = Field(min_length=5, max_length=2000)
    effective_date: date
    new_installments: int = Field(ge=1, le=360)
    new_rate: Optional[Decimal] = Field(default=None, ge=0)
    grace_periods: int = Field(default=0, ge=0, le=12)
    overdue_treatment: Literal["KEEP_DUE", "SPREAD", "CAPITALISE"] = "SPREAD"


class AcceptIn(BaseModel):
    accepted_on: date
    method: Literal["WET_SIGNATURE", "ELECTRONIC", "THUMBPRINT"] = "WET_SIGNATURE"


def _mod(m: LoanModification, names: dict, loan: Optional[Loan] = None, user: Optional[CurrentUser] = None) -> dict:
    out = {"id": str(m.id), "number": m.number, "loan_id": str(m.loan_id), "account_no": loan.account_no if loan else None,
           "currency": loan.currency if loan else None, "mod_type": m.mod_type, "reason": m.reason, "status": m.status,
           "effective_date": m.effective_date.isoformat(), "new_installments": m.new_installments, "new_rate": str(m.new_rate),
           "grace_periods": m.grace_periods, "overdue_treatment": m.overdue_treatment, "comparison": m.comparison,
           "requested_by": names.get(m.created_by), "requested_at": m.created_at.isoformat(), "decided_by": names.get(m.decided_by),
           "decision_note": m.decision_note, "accepted_on": m.accepted_on.isoformat() if m.accepted_on else None,
           "acceptance_method": m.acceptance_method, "executed_at": m.executed_at.isoformat() if m.executed_at else None,
           "from_version": m.from_version, "to_version": m.to_version, "old_terms": m.old_terms, "new_terms": m.new_terms,
           "dpd_before": m.dpd_before}
    if user:
        decider = m.created_by != user.id and user.has_permission("modifications", "approve")
        out["actions"] = [a for a, ok_ in (("approve", m.status == "PENDING_APPROVAL" and decider),
                                           ("reject", m.status == "PENDING_APPROVAL" and decider),
                                           ("accept", m.status == "APPROVED" and user.has_permission("modifications", "update")),
                                           ("cancel", m.status in ("PENDING_APPROVAL", "APPROVED", "ACCEPTED")
                                            and user.has_permission("modifications", "cancel"))) if ok_]
    return out


async def _policy(db, loan: Loan, ctx: svc.Ctx, version) -> list[dict]:
    """Product rescheduling rules (FR-RST-002): breaches are exceptions that need exception authority to approve."""
    rule = version.rescheduling or {}
    out = []
    if not rule.get("allowed", True):
        out.append({"code": "NOT_ALLOWED", "message": "The product does not allow rescheduling"})
    done = (await db.execute(select(func.count(LoanModification.id)).where(LoanModification.loan_id == loan.id,
                                                                          LoanModification.status == "EXECUTED"))).scalar_one()
    if rule.get("max_times") is not None and done >= int(rule["max_times"]):
        out.append({"code": "MAX_TIMES", "message": f"The loan was already modified {done} time(s); the product allows {rule['max_times']}"})
    paid = sum(1 for i in ctx.insts if i.billed and all(svc.unpaid(i, c) <= 0 for c in svc.ALLOC))
    if rule.get("min_paid_installments") and paid < int(rule["min_paid_installments"]):
        out.append({"code": "MIN_PAID", "message": f"{paid} installment(s) paid; the product requires {rule['min_paid_installments']}"})
    return out


async def _capitalisation_allowed(db, mod_type: str) -> None:
    """FR-RST-007: capitalisation only in a restructuring, and only once the Owner has switched it on after the legal
    review (V-01, V-09)."""
    from app.services.common import get_system_settings
    on = bool((((await get_system_settings(db)).extra or {}).get("features") or {}).get("capitalisation", False))
    if not on:
        raise unprocessable("CAPITALISATION_NOT_VERIFIED", "Capitalisation of overdue amounts is switched off until the legal review "
                            "(Organisation -> Feature modules)", "ការបូកបញ្ចូលចំនួនហួសកំណត់ មិនទាន់អនុញ្ញាត")
    if mod_type != "RESTRUCTURE":
        raise unprocessable("VALIDATION_FAILED", "Overdue interest is capitalised only in a restructuring", "ការបូកការប្រាក់ធ្វើបានតែក្នុងការរៀបចំឡើងវិញ")


@router.post("/loans/{loan_id}/modifications", status_code=201)
async def request_modification(loan_id: uuid.UUID, payload: ModIn, request: Request,
                               current_user: CurrentUser = Depends(require_permission("modifications", "create")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    _active(loan)
    if payload.mod_type not in EXECUTABLE_TYPES:
        raise unprocessable("MODIFICATION_TYPE_NOT_SUPPORTED", "Refinancing is a new loan application that names this loan (FR-RST-009)",
                            "ការរៀបចំហិរញ្ញប្បទានឡើងវិញធ្វើតាមពាក្យស្នើឥណទានថ្មី")
    if payload.overdue_treatment == "CAPITALISE":
        await _capitalisation_allowed(db, payload.mod_type)
    if payload.effective_date < date.today():
        raise unprocessable("VALIDATION_FAILED", "The effective date cannot be in the past", "ថ្ងៃចូលជាធរមានមិនអាចនៅអតីតកាល")
    open_ = (await db.execute(select(LoanModification).where(LoanModification.loan_id == loan.id, LoanModification.status.in_(
        ("PENDING_APPROVAL", "APPROVED", "ACCEPTED"))))).scalars().first()
    if open_:
        raise conflict("MODIFICATION_OPEN", f"{open_.number} is still open", "មានសំណើកែប្រែកំពុងដំណើរការ")
    ctx = await _ctx(db, loan, current_user)
    version = await lc.product_version(db, loan)
    rate = payload.new_rate if payload.new_rate is not None else loan.rate
    probe = LoanModification(number="-", loan_id=loan.id, branch_id=loan.branch_id, mod_type=payload.mod_type, reason=payload.reason,
                             effective_date=payload.effective_date, new_installments=payload.new_installments, new_rate=rate,
                             grace_periods=payload.grace_periods, overdue_treatment=payload.overdue_treatment)
    rows, summary = await lc.modification_rows(ctx, probe, payload.effective_date, version)
    future = [i for i in ctx.insts if not i.billed]
    comparison = {
        "before": {"rate": str(loan.rate), "remaining_installments": len(future),
                   "installment": str(q2(future[min(1, len(future) - 1)].principal + future[min(1, len(future) - 1)].interest)) if future else None,
                   "maturity": ctx.insts[-1].due_date.isoformat() if ctx.insts else None,
                   "principal_outstanding": str(ctx.bal.principal_outstanding),
                   "dpd": svc.dpd(ctx.insts, date.today(), tolerance=ctx.tolerance),
                   "amount_overdue": str(svc.amount_overdue(ctx.insts, date.today() + timedelta(days=1))),
                   "remaining_interest": str(q2(sum((i.interest for i in future), ZERO)))},
        "after": {"rate": str(rate), **summary, "maturity": rows[-1]["due_date"].isoformat() if rows else None,
                  "installment": str(q2(rows[-1]["principal"] + rows[-1]["interest"])) if rows else None},
        "policy_exceptions": await _policy(db, loan, ctx, version),
        "schedule": [{"no": k + 1, "due_date": r["due_date"].isoformat(), "principal": str(q2(r["principal"])), "interest": str(q2(r["interest"])),
                      "carried_interest": str(q2(r.get("carried_interest", ZERO))), "fee": str(q2(r.get("fee", ZERO))),
                      "penalty": str(q2(r.get("penalty", ZERO))), "kept": bool(r.get("billed"))} for k, r in enumerate(rows)],
    }
    await db.rollback()
    loan = await _loan(db, loan_id, current_user)
    m = LoanModification(number=await next_document_number(db, "MODIFICATION", "MOD"), loan_id=loan.id, branch_id=loan.branch_id,
                         mod_type=payload.mod_type, reason=payload.reason, effective_date=payload.effective_date,
                         new_installments=payload.new_installments, new_rate=rate, grace_periods=payload.grace_periods,
                         overdue_treatment=payload.overdue_treatment, comparison=comparison, status="PENDING_APPROVAL", created_by=current_user.id)
    db.add(m)
    await db.flush()
    await _audit(db, request, current_user, "REQUEST", "LoanModification", m.id, None,
                 {"number": m.number, "loan": loan.account_no, "type": m.mod_type, "treatment": m.overdue_treatment}, payload.reason)
    from app.api.v1.notifications import notify
    await notify(db, title=f"Loan modification to approve: {loan.account_no}", message=f"{m.number} {m.mod_type.lower()}",
                 severity="INFO", href=f"/loans/{loan.id}?tab=modifications", role_code="BRMGR", entity_type="LoanModification", entity_id=str(m.id))
    await db.commit()
    return ok(_mod(m, await _names(db), loan, current_user))


@router.get("/loans/{loan_id}/modifications")
async def loan_modifications(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("modifications", "view")),
                             db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    rows = (await db.execute(select(LoanModification).where(LoanModification.loan_id == loan.id).order_by(LoanModification.created_at.desc()))).scalars().all()
    names = await _names(db)
    return ok([_mod(m, names, loan, current_user) for m in rows])


@router.get("/modifications")
async def list_modifications(status: Optional[str] = None, current_user: CurrentUser = Depends(require_permission("modifications", "view")),
                             db: AsyncSession = Depends(get_db)):
    stmt = select(LoanModification, Loan).join(Loan, Loan.id == LoanModification.loan_id).order_by(LoanModification.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(LoanModification.status == status)
    if (s := branch_scope(current_user)) is not None:
        stmt = stmt.where(LoanModification.branch_id == s)
    names = await _names(db)
    return ok([_mod(m, names, l, current_user) for m, l in (await db.execute(stmt)).all()])


async def _modification(db, mid, user) -> LoanModification:
    m = (await db.execute(select(LoanModification).where(LoanModification.id == mid))).scalar_one_or_none()
    if not m:
        raise not_found("Modification")
    ensure_in_scope(user, m.branch_id, "Modification")
    return m


@router.post("/modifications/{mid}/approve")
async def approve_modification(mid: uuid.UUID, payload: NoteIn, request: Request,
                               current_user: CurrentUser = Depends(require_permission("modifications", "approve")), db: AsyncSession = Depends(get_db)):
    m = await _modification(db, mid, current_user)
    assert_transition(MODIFICATION_TRANSITIONS, m.status, "APPROVED", "Modification")
    assert_not_self_approval(m.created_by, current_user.id)
    loan = await _loan(db, m.loan_id, current_user)
    bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan.id))).scalar_one()
    usd = await usd_equivalent(db, bal.principal_outstanding, loan.currency)
    from app.services import authority
    await authority.check(db, current_user, "RESTRUCTURE", usd, "USD", "The outstanding principal")  # FR-AUTH-006
    if (m.comparison or {}).get("policy_exceptions") and not current_user.has_permission("exceptions", "approve"):
        raise AppException(403, "EXCEPTION_AUTHORITY_REQUIRED", "The request breaks product rescheduling rules; exception authority is required",
                           "សំណើនេះផ្ទុយនឹងលក្ខខណ្ឌផលិតផល ត្រូវការសិទ្ធិអនុម័តករណីលើកលែង")
    m.status, m.decided_by, m.decided_at, m.decision_note = "APPROVED", current_user.id, _now(), payload.comment
    await _audit(db, request, current_user, "APPROVE", "LoanModification", m.id, {"status": "PENDING_APPROVAL"}, {"status": "APPROVED"}, payload.comment)
    await db.commit()
    return ok(_mod(m, await _names(db), loan, current_user))


@router.post("/modifications/{mid}/reject")
async def reject_modification(mid: uuid.UUID, payload: ReasonIn, request: Request,
                              current_user: CurrentUser = Depends(require_permission("modifications", "approve")), db: AsyncSession = Depends(get_db)):
    m = await _modification(db, mid, current_user)
    assert_transition(MODIFICATION_TRANSITIONS, m.status, "REJECTED", "Modification")
    assert_not_self_approval(m.created_by, current_user.id)
    m.status, m.decided_by, m.decided_at, m.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT", "LoanModification", m.id, {"status": "PENDING_APPROVAL"}, {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_mod(m, await _names(db), None, current_user))


@router.post("/modifications/{mid}/cancel")
async def cancel_modification(mid: uuid.UUID, payload: ReasonIn, request: Request,
                              current_user: CurrentUser = Depends(require_permission("modifications", "cancel")), db: AsyncSession = Depends(get_db)):
    m = await _modification(db, mid, current_user)
    prev = m.status
    assert_transition(MODIFICATION_TRANSITIONS, m.status, "CANCELLED", "Modification")
    m.status, m.decision_note = "CANCELLED", payload.reason
    await _audit(db, request, current_user, "CANCEL", "LoanModification", m.id, {"status": prev}, {"status": "CANCELLED"}, payload.reason)
    await db.commit()
    return ok(_mod(m, await _names(db), None, current_user))


@router.post("/modifications/{mid}/accept")
async def accept_modification(mid: uuid.UUID, payload: AcceptIn, request: Request,
                              current_user: CurrentUser = Depends(require_permission("modifications", "update")), db: AsyncSession = Depends(get_db)):
    """Borrower acceptance of the new terms (recorded before execution); executes now when the effective date has come."""
    m0 = await _modification(db, mid, current_user)
    async with svc.loan_lock(m0.loan_id):
        loan = await _loan(db, m0.loan_id, current_user)
        await svc.lock_loan(db, loan.id)
        m = await _modification(db, mid, current_user)
        assert_transition(MODIFICATION_TRANSITIONS, m.status, "ACCEPTED", "Modification")
        if payload.accepted_on > date.today():
            raise unprocessable("VALIDATION_FAILED", "The acceptance date cannot be in the future", "ថ្ងៃទទួលយកមិនអាចនៅអនាគត")
        m.status, m.accepted_on, m.acceptance_method, m.accepted_recorded_by = "ACCEPTED", payload.accepted_on, payload.method, current_user.id
        await _audit(db, request, current_user, "ACCEPT", "LoanModification", m.id, {"status": "APPROVED"},
                     {"status": "ACCEPTED", "accepted_on": payload.accepted_on.isoformat(), "method": payload.method})
        if m.effective_date <= date.today():
            _active(loan)
            ctx = await _ctx(db, loan, current_user)
            v = await lc.execute_modification(ctx, m, await lc.product_version(db, loan))
            m.status, m.executed_at, m.executed_by = "EXECUTED", _now(), current_user.id
            await _audit(db, request, current_user, "EXECUTE", "LoanModification", m.id, {"schedule_version": m.from_version},
                         {"schedule_version": v, "terms_version": loan.terms_version, "dpd_before": m.dpd_before,
                          "dpd_after": svc.dpd(ctx.insts, date.today(), tolerance=ctx.tolerance)})
        await db.commit()
        return ok(_mod(m, await _names(db), loan, current_user))


@router.get("/modifications/{mid}/agreement")
async def modification_agreement(mid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("modifications", "view")),
                                 db: AsyncSession = Depends(get_db)):
    """Restructuring agreement (FR-RST-005) with old and new terms and the new schedule."""
    m = await _modification(db, mid, current_user)
    loan = await _loan(db, m.loan_id, current_user)
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    c = m.comparison or {}
    before, after = c.get("before", {}), c.get("after", {})
    rows = [[str(r["no"]), date.fromisoformat(r["due_date"]).strftime("%d/%m/%Y"), f"{Decimal(r['principal']):,.2f}", f"{Decimal(r['interest']):,.2f}",
             f"{Decimal(r['principal']) + Decimal(r['interest']) + Decimal(r.get('fee', '0')) + Decimal(r.get('penalty', '0')):,.2f}"]
            for r in c.get("schedule", [])]
    data = await _pdf(db, "Loan modification agreement", f"{m.number} · {m.mod_type.title()}",
                      [("Borrower", f"{b.name_en} ({b.customer_code})"), ("Loan", loan.account_no), ("Effective date", m.effective_date.strftime("%d/%m/%Y")),
                       ("Reason", m.reason), ("Rate", f"{before.get('rate')} % -> {after.get('rate')} %"),
                       ("Remaining installments", f"{before.get('remaining_installments')} -> {after.get('installments')}"),
                       ("Overdue amounts", "Kept due on their dates" if m.overdue_treatment == "KEEP_DUE" else "Interest spread over the new installments; not capitalised")],
                      ["No", "Due date", "Principal", "Interest", f"Total ({loan.currency})"], rows,
                      [("Principal rescheduled", f"{Decimal(after.get('principal_rescheduled', '0')):,.2f} {loan.currency}")],
                      "All other terms of the original agreement remain in force. Signed by the borrower and the lender.")
    return _pdf_response(data, f"{m.number}.pdf")


# ============================================================================ schedule versions (FR-LOAN-008, FR-RST-006)
@router.get("/loans/{loan_id}/schedule-versions")
async def schedule_versions(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("loans", "view")),
                            db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan.id))).scalar_one_or_none()
    rows = (await db.execute(select(LoanInstallment).where(LoanInstallment.loan_id == loan.id)
                             .order_by(LoanInstallment.schedule_version, LoanInstallment.no))).scalars().all()
    mods = {m.to_version: m for m in (await db.execute(select(LoanModification).where(LoanModification.loan_id == loan.id,
                                                                                       LoanModification.to_version.is_not(None)))).scalars().all()}
    versions: dict[int, list] = {}
    for i in rows:
        versions.setdefault(i.schedule_version, []).append(i)
    out = []
    for v, insts in sorted(versions.items()):
        m = mods.get(v)
        out.append({"version": v, "current": bool(bal and bal.schedule_version == v), "created_at": insts[0].created_at.isoformat(),
                    "source": m.number if m else ("Original" if v == min(versions) else "Prepayment / settlement"),
                    "installments": _rows(insts),
                    "total_principal": str(q2(sum((i.principal for i in insts), ZERO))),
                    "total_interest": str(q2(sum((i.interest for i in insts), ZERO)))})
    return ok({"terms_version": loan.terms_version, "versions": out})
