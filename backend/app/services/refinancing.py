"""Refinancing (phase 9, FR-RST-009): a new loan whose disbursement pays off an existing loan of the same borrower.

The application names the loan it refinances. At disbursement the old loan's early-settlement amount on the value date is
taken out of the new loan's proceeds: the new loan's journal credits the refinancing clearing account (2190) for the payoff,
and the old loan is settled by an internal repayment (method REFINANCE) that debits the same clearing account, so it nets
to zero. The old loan closes as Closed - early settlement with the new loan named in its history. Only the remainder
(gross - deducted fees - payoff) is paid out.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict
from app.models.ledger import Repayment
from app.models.origination import Loan
from app.services import lifecycle as lc
from app.services import servicing as svc
from app.services.common import get_system_settings, next_document_number
from app.services.posting import q2


async def enabled(db: AsyncSession) -> bool:
    return bool((((await get_system_settings(db)).extra or {}).get("features") or {}).get("refinancing", False))


async def check_target(db: AsyncSession, borrower_id, loan_id, currency: str, exclude_application=None) -> Loan:
    from app.models.origination import LoanApplication

    old = (await db.execute(select(Loan).where(Loan.id == loan_id))).scalar_one_or_none()
    if not old or old.borrower_id != borrower_id:
        raise conflict("REFINANCE_TARGET_INVALID", "The loan to refinance must belong to the same borrower", "ឥណទានត្រូវតែជារបស់អ្នកខ្ចីដដែល")
    if old.status != "ACTIVE":
        raise conflict("REFINANCE_TARGET_INVALID", f"Loan {old.account_no} is {old.status}; only an active loan can be refinanced",
                       "អាចរៀបចំហិរញ្ញប្បទានឡើងវិញបានតែឥណទានសកម្ម")
    if old.currency != currency:
        raise conflict("REFINANCE_TARGET_INVALID", "The new loan must be in the currency of the loan it refinances",
                       "ឥណទានថ្មីត្រូវតែជារូបិយប័ណ្ណដូចឥណទានចាស់")
    q = select(LoanApplication.id, LoanApplication.reference).where(LoanApplication.refinances_loan_id == loan_id,
                                                LoanApplication.status.notin_(("REJECTED", "WITHDRAWN", "EXPIRED", "CANCELLED")))
    if exclude_application is not None:
        q = q.where(LoanApplication.id != exclude_application)
    other = (await db.execute(q)).first()
    if other:
        raise conflict("REFINANCE_TARGET_INVALID", f"Application {other.reference or '(draft)'} already refinances this loan",
                       "មានពាក្យស្នើផ្សេងកំពុងរៀបចំហិរញ្ញប្បទានឥណទាននេះឡើងវិញ")
    return old


async def estimate(db: AsyncSession, old: Loan, user_id, on: date) -> Decimal:
    """Payoff on a date without changing anything (savepoint rolled back)."""
    sp = await db.begin_nested()
    try:
        ctx = await svc.load_ctx(db, old, user_id)
        q = await lc.quote(ctx, on, await lc.product_version(db, old), None)
        return q2(Decimal(q["total"]))
    finally:
        await sp.rollback()


async def settle(db: AsyncSession, user_id, old: Loan, on: date, new_loan: Loan, reference: str) -> tuple[Repayment, Decimal]:
    """Settle the old loan on the disbursement value date with an internal REFINANCE repayment. Caller holds the loan lock."""
    from app.api.v1.repayments import after_payment

    ctx = await svc.load_ctx(db, old, user_id)
    version = await lc.product_version(db, old)
    q = await lc.quote(ctx, on, version, None)
    await lc.prepare_settlement(ctx, on, q)
    await svc.apply_unapplied(ctx, on)
    amount = q2(svc.total_due(ctx, on))
    rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=old.id, branch_id=old.branch_id,
                    amount=amount, currency=old.currency, method="REFINANCE", value_date=on, kind="SETTLEMENT",
                    note=f"Refinanced by {new_loan.account_no} ({reference})", status="COMPLETED", created_by=user_id)
    db.add(rep)
    await db.flush()
    await db.refresh(rep, attribute_names=["allocations"])
    if amount > 0:
        await svc.apply_payment(ctx, rep)
    await after_payment(db, ctx, rep, date.today())
    rep.balances_after = svc.cache_view(ctx, date.today())
    from app.models.origination import LoanStatusHistory
    h = (await db.execute(select(LoanStatusHistory).where(LoanStatusHistory.loan_id == old.id)
                          .order_by(LoanStatusHistory.created_at.desc()))).scalars().first()
    if h is not None and h.to_status == old.status:
        h.reason = f"Early settlement: refinanced by {new_loan.account_no} ({reference})"
    old.status_reason = f"Refinanced by {new_loan.account_no}"
    return rep, amount


def payoff_status(old: Optional[Loan]) -> Optional[dict]:
    if old is None:
        return None
    return {"loan_id": str(old.id), "account_no": old.account_no, "status": old.status}
