"""Accounting recognition policies (FR-ACC-006, FR-ACC-007, FR-PEN-009, BR-ACC-002). Phase 8.

Contractual amounts (what the borrower owes) are never changed here; only where the income side of a journal goes.

Settings (system settings extra.accounting), confirmed by the accountant (V-10):
    accrual_suspension_dpd          int or null. When a loan's DPD goes above it, interest (and penalties) charged from then
                                    on are credited to "in suspense" contra accounts instead of income.
    reverse_accrued_on_suspension   bool (default true). On entering suspension, interest receivable already recognised
                                    is moved from income to suspense.
    fee_recognition                 {fee code: ON_CHARGE | ON_COLLECTION | DEFERRED}. ON_COLLECTION credits suspense
                                    until the fee is paid; DEFERRED (fees deducted at disbursement) credits deferred fee
                                    income, recognised straight-line to the final due date by end of day.
Suspense is released to income when the borrower pays the component (inside the payment journal, so a payment reversal
mirrors it), when it is waived, and when the loan is written off.
A loan leaves suspension when it has no overdue amount; what is still in suspense then waits for collection.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.models.accounting import JournalEntry, JournalLine
from app.models.origination import Loan
from app.services.posting import Line, cr, dr, post_journal, q2, resolve_account

ZERO = Decimal("0.00")
TREATMENTS = ("ON_CHARGE", "ON_COLLECTION", "DEFERRED")
# Codes of charges raised by the system itself (product fee codes are added from the product catalogue)
SYSTEM_FEE_CODES = {"LATE_FEE": "Late fee", "PENALTY_INTEREST": "Penalty interest", "PREPAYMENT_FEE": "Prepayment fee",
                    "EARLY_SETTLEMENT_FEE": "Early settlement fee", "PAWN_EXTENSION_FEE": "Pawn extension fee"}
SUSPENSE = {"INTEREST": ("INTEREST_SUSPENSE", "INTEREST_INCOME", "INTEREST_RECEIVABLE"),
            "FEE": ("FEE_SUSPENSE", "FEE_INCOME", "FEE_RECEIVABLE"),
            "PENALTY": ("PENALTY_SUSPENSE", "PENALTY_INCOME", "PENALTY_RECEIVABLE")}
LIVE = ("POSTED", "REVERSED")


def policy_from(extra: Optional[dict]) -> dict:
    a = dict((extra or {}).get("accounting") or {})
    dpd = a.get("accrual_suspension_dpd")
    fees = {str(k).upper(): str(v).upper() for k, v in (a.get("fee_recognition") or {}).items() if str(v).upper() in TREATMENTS}
    return {"accrual_suspension_dpd": int(dpd) if dpd not in (None, "") else None,
            "reverse_accrued_on_suspension": bool(a.get("reverse_accrued_on_suspension", True)),
            "fee_recognition": fees}


async def policy(db: AsyncSession) -> dict:
    from app.services.common import get_system_settings
    return policy_from((await get_system_settings(db)).extra)


def treatment(pol: dict, code: Optional[str]) -> str:
    return (pol.get("fee_recognition") or {}).get((code or "").upper(), "ON_CHARGE")


def charge_income_role(ctx, component: str, code: Optional[str]) -> str:
    """Income role for a fee or penalty charged now."""
    suspense, income, _ = SUSPENSE[component]
    pol = getattr(ctx, "policy", None) or {}
    code = code or ("PENALTY_INTEREST" if component == "PENALTY" else None)
    if ctx.bal.accrual_suspended or treatment(pol, code) in ("ON_COLLECTION", "DEFERRED"):
        return suspense
    return income


def interest_income_role(ctx) -> str:
    return "INTEREST_SUSPENSE" if ctx.bal.accrual_suspended else "INTEREST_INCOME"


async def _codes(ctx) -> dict[str, str]:
    """component -> mapped suspense account code (components without a mapping are left out)."""
    cache = getattr(ctx, "_suspense_codes", None)
    if cache is not None:
        return cache
    out = {}
    for comp, (role, _, _) in SUSPENSE.items():
        try:
            out[comp] = await resolve_account(ctx.db, role, ctx.product_id, ctx.loan.branch_id)
        except AppException:
            continue
    ctx._suspense_codes = out
    return out


async def suspense_balances(ctx) -> dict[str, Decimal]:
    """What this loan still holds in suspense, per component (credit-normal), from the general ledger."""
    codes = await _codes(ctx)
    if not codes:
        return {}
    rows = (await ctx.db.execute(select(JournalLine.account_code, func.sum(JournalLine.credit) - func.sum(JournalLine.debit))
                                 .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                                 .where(JournalEntry.loan_id == ctx.loan.id, JournalEntry.status.in_(LIVE),
                                        JournalLine.account_code.in_(set(codes.values())))
                                 .group_by(JournalLine.account_code))).all()
    by_code = {c: q2(v or 0) for c, v in rows}
    return {comp: max(by_code.get(code, ZERO), ZERO) for comp, code in codes.items()}


async def release_lines(ctx, paid: dict[str, Decimal], held: Optional[dict[str, Decimal]] = None) -> list[Line]:
    """Lines moving suspense to income for amounts collected (paid: component -> amount)."""
    if not any(v > 0 for v in paid.values()):
        return []
    held = held if held is not None else await suspense_balances(ctx)
    out: list[Line] = []
    for comp, amt in paid.items():
        take = min(q2(amt), held.get(comp, ZERO))
        if take > 0:
            role, income, _ = SUSPENSE[comp]
            out += [dr(role, take, "Released on collection"), cr(income, take, "Released on collection")]
            held[comp] = q2(held[comp] - take)
    return out


async def reduction_lines(ctx, component: str, amount: Decimal) -> list[Line]:
    """A fee or penalty reduced (waiver, recalculation): unrecognised suspense goes first, then income."""
    role, income, receivable = SUSPENSE[component]
    held = (await suspense_balances(ctx)).get(component, ZERO)
    take = min(q2(amount), held)
    return [dr(role, take), dr(income, q2(amount - take)), cr(receivable, amount)]


# ----------------------------------------------------------------------------- end of day: suspension state
async def update_suspension(ctx, d: date) -> Optional[str]:
    """Enter or leave accrual suspension (FR-ACC-006). Returns "SUSPENDED" / "RESUMED" / None."""
    from app.services import servicing as svc

    pol = getattr(ctx, "policy", None) or {}
    limit = pol.get("accrual_suspension_dpd")
    dpd = svc.dpd(ctx.insts, d, tolerance=ctx.tolerance)
    if not ctx.bal.accrual_suspended:
        if limit is None or dpd <= limit:
            return None
        ctx.bal.accrual_suspended = True
        if pol.get("reverse_accrued_on_suspension", True):
            held = await suspense_balances(ctx)
            interest = q2(ctx.bal.interest_accrued + ctx.bal.interest_due) - held.get("INTEREST", ZERO)
            if interest > 0:
                await ctx.journal(d, "ACCRUAL_SUSPENSION", None, f"Interest moved to suspense at {dpd} days past due",
                                  [dr("INTEREST_INCOME", interest), cr("INTEREST_SUSPENSE", interest)])
        return "SUSPENDED"
    if svc.amount_overdue(ctx.insts, d + timedelta(days=1)) <= 0 and dpd == 0:
        ctx.bal.accrual_suspended = False
        return "RESUMED"
    return None


# ----------------------------------------------------------------------------- end of day: deferred fee amortisation
async def amortise_fees(db: AsyncSession, user_id, d: date) -> dict[str, str]:
    """Straight-line recognition of deferred fee income from disbursement to the final due date; the remainder is
    recognised when the loan closes or is written off."""
    try:
        code = await resolve_account(db, "DEFERRED_FEE_INCOME")
    except AppException:
        return {}
    rows = (await db.execute(select(JournalEntry.loan_id, JournalEntry.currency, func.sum(JournalLine.credit), func.sum(JournalLine.debit))
                             .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                             .where(JournalLine.account_code == code, JournalEntry.status.in_(LIVE), JournalEntry.loan_id.is_not(None))
                             .group_by(JournalEntry.loan_id, JournalEntry.currency))).all()
    out: dict[str, Decimal] = {}
    from app.models.ledger import LoanBalance, LoanInstallment
    for loan_id, cur, credits, debits in rows:
        deferred, recognised = q2(credits or 0), q2(debits or 0)
        if deferred - recognised <= 0:
            continue
        loan = (await db.execute(select(Loan).where(Loan.id == loan_id))).scalar_one()
        bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan_id))).scalar_one_or_none()
        if loan.status == "ACTIVE" and bal and bal.activated_on:
            last_due = (await db.execute(select(func.max(LoanInstallment.due_date)).where(
                LoanInstallment.loan_id == loan_id, LoanInstallment.schedule_version == bal.schedule_version))).scalar_one()
            total_days = max(((last_due or d) - bal.activated_on).days, 1)
            elapsed = min(max((d - bal.activated_on).days, 0), total_days)
            target = q2(deferred * elapsed / total_days)
        else:  # closed, settled or written off: nothing left to spread over
            target = deferred
        delta = q2(target - recognised)
        if delta <= 0:
            continue
        from app.services.servicing import product_id_of
        await post_journal(db, user_id=user_id, value_date=d, currency=cur, source_type="FEE_AMORTISATION",
                           description=f"{loan.account_no}: deferred fee income recognised to {d.isoformat()}",
                           lines=[dr("DEFERRED_FEE_INCOME", delta), cr("FEE_INCOME", delta)], loan_id=loan.id,
                           branch_id=loan.branch_id, product_id=await product_id_of(db, loan))
        out[cur] = q2(out.get(cur, ZERO) + delta)
    return {k: str(v) for k, v in out.items()}


def disbursement_fee_lines(pol: dict, fees: list[dict]) -> list[Line]:
    """Credit side for fees deducted at disbursement: income, or deferred fee income for DEFERRED codes."""
    now, later = ZERO, ZERO
    for f in fees or []:
        amt = q2(Decimal(str(f.get("amount") or "0")))
        if treatment(pol, f.get("code")) == "DEFERRED":
            later += amt
        else:
            now += amt
    return [cr("FEE_INCOME", now), cr("DEFERRED_FEE_INCOME", later)]
