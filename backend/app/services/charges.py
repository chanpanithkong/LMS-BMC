"""PEN (§6.17): penalty interest and late fees, recalculated from payment history (FR-PEN-002/004/008).

Penalty interest for installment i up to date T (rule from the loan's terms snapshot, BR-PEN-001):
    Σ over days d = due + grace + 1 .. T of  base_d × daily_rate
where base_d is the installment's unpaid base at the start of day d (payments with value date >= d are added back),
base = principal + interest (OVERDUE_INSTALLMENT) or principal only (OVERDUE_PRINCIPAL). The total is rounded once.
Each run posts only the difference against what was already charged, so a backdated payment or a reversal moves the
charge in either direction (a reduction never exceeds the unpaid penalty). Waived amounts stay counted as charged.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select

from app.models.ledger import LoanInstallment, Repayment, RepaymentAllocation
from app.models.servicing import PenaltyCharge
from app.services import servicing as svc
from app.services.posting import cr, dr, q2

ZERO = Decimal("0.00")


def penalty_rule(ctx: svc.Ctx) -> dict:
    p = dict((ctx.loan.terms_snapshot or {}).get("penalty") or {})
    return {"daily_rate_pct": str(p.get("daily_rate_pct") or "0"), "base": p.get("base") or "OVERDUE_INSTALLMENT",
            "grace_days": int(p.get("grace_days") or 0), "cap_pct_installment": p.get("cap_pct_installment"),
            "late_fee": p.get("late_fee")}


def _base(i: LoanInstallment, rule: dict) -> Decimal:
    unpaid = q2(i.principal - i.principal_paid)
    if rule["base"] != "OVERDUE_PRINCIPAL":
        unpaid += q2(i.interest - i.interest_paid)
    return unpaid


async def _later_payments(ctx: svc.Ctx) -> dict:
    """(installment_no) -> [(value_date, amount of base paid)] for live allocations of the current schedule version."""
    since = min((i.created_at for i in ctx.insts if i.created_at), default=None)
    stmt = (select(RepaymentAllocation.installment_no, RepaymentAllocation.component, RepaymentAllocation.amount,
                   Repayment.value_date, RepaymentAllocation.created_at)
            .join(Repayment, Repayment.id == RepaymentAllocation.repayment_id)
            .where(Repayment.loan_id == ctx.loan.id, RepaymentAllocation.reversed.is_(False),
                   RepaymentAllocation.component.in_(("PRINCIPAL", "INTEREST"))))
    out: dict = {}
    for no, comp, amt, vd, created in (await ctx.db.execute(stmt)).all():
        if since is not None and created is not None and _naive(created) < _naive(since):
            continue
        out.setdefault(no, []).append((vd, comp, q2(amt)))
    return out


def _naive(dt):
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


def target_penalty(i: LoanInstallment, rule: dict, upto: date, payments: list, start_floor: Optional[date]) -> tuple[Decimal, Decimal]:
    """(penalty interest, late fee) the installment should carry when calculated to `upto`."""
    start = i.due_date + timedelta(days=rule["grace_days"] + 1)
    if start_floor and start < start_floor:
        start = start_floor
    if start > upto:
        return ZERO, ZERO
    rate = Decimal(rule["daily_rate_pct"]) / Decimal(100)
    base_now = _base(i, rule)
    pays = [(vd, amt) for vd, comp, amt in payments if rule["base"] != "OVERDUE_PRINCIPAL" or comp == "PRINCIPAL"]
    total = Decimal(0)
    d = start
    while d <= upto:
        base = base_now + sum((a for vd, a in pays if vd >= d), ZERO)
        if base > 0:
            total += base * rate
        d += timedelta(days=1)
    pen = q2(total)
    cap = rule.get("cap_pct_installment")
    if cap not in (None, ""):
        pen = min(pen, q2((i.principal + i.interest) * Decimal(str(cap)) / 100))
    fee = ZERO
    lf = rule.get("late_fee") or {}
    if lf.get("amount") and (base_now + sum((a for vd, a in pays if vd >= start), ZERO)) > 0:
        fee = q2(Decimal(str(lf["amount"])))
    return pen, fee


async def _charge_row(ctx: svc.Ctx, no: int, kind: str) -> PenaltyCharge:
    pc = (await ctx.db.execute(select(PenaltyCharge).where(PenaltyCharge.loan_id == ctx.loan.id,
                                                           PenaltyCharge.schedule_version == ctx.bal.schedule_version,
                                                           PenaltyCharge.installment_no == no, PenaltyCharge.kind == kind))).scalar_one_or_none()
    if pc is None:
        pc = PenaltyCharge(loan_id=ctx.loan.id, schedule_version=ctx.bal.schedule_version, installment_no=no, kind=kind,
                           charged=ZERO, waived=ZERO, rule={}, created_by=ctx.user_id)
        ctx.db.add(pc)
    return pc


async def reduce_charge(ctx: svc.Ctx, no: int, component: str, amount: Decimal, value_date: date, txn_type: str,
                        source_type: str, reason: str, source_id=None):
    """Lower an installment's unpaid fee or penalty (recalculation, waiver): contra income, receivable reduced."""
    from app.services.recognition import reduction_lines
    i = ctx.inst(no)
    if component == "FEE":
        i.fee = q2(i.fee - amount)
    else:
        i.penalty = q2(i.penalty - amount)
    lines = await reduction_lines(ctx, component, amount)  # suspense first, then income (FR-PEN-009)
    j = await ctx.journal(value_date, source_type, source_id, f"{component.title()} reduced on installment {no}: {reason}", lines)
    ctx.txn(txn_type, component, -amount, value_date, source_type, source_id, installment_no=no, journal_id=j.id if j else None,
            note=reason[:300])
    return j


async def recalc_penalties(ctx: svc.Ctx, as_of: date, reason: str = "Daily calculation") -> Decimal:
    """Bring every billed installment's penalty and late fee to the rule's result. Returns the net amount posted."""
    rule = penalty_rule(ctx)
    if Decimal(rule["daily_rate_pct"]) <= 0 and not (rule.get("late_fee") or {}).get("amount"):
        return ZERO
    payments = await _later_payments(ctx)
    net = ZERO
    for i in ctx.insts:
        if not i.billed or i.due_date >= as_of:
            continue
        for kind, comp in (("PENALTY_INTEREST", "PENALTY"), ("LATE_FEE", "FEE")):
            pc = await _charge_row(ctx, i.no, kind)
            upto = max(as_of, pc.calculated_to or as_of)
            pen, fee = target_penalty(i, rule, upto, payments.get(i.no, []), ctx.bal.schedule_from)
            target = pen if kind == "PENALTY_INTEREST" else fee
            delta = q2(target - pc.charged)
            if delta > 0:
                await svc.charge(ctx, i.no, comp, delta, as_of, f"{kind.replace('_', ' ').lower()} to {upto.isoformat()}", kind)
                pc.charged = q2(pc.charged + delta)
                net += delta
            elif delta < 0:
                unpaid = q2((i.penalty - i.penalty_paid) if comp == "PENALTY" else (i.fee - i.fee_paid))
                cut = min(-delta, max(unpaid, ZERO))
                if cut > 0:
                    await reduce_charge(ctx, i.no, comp, cut, as_of, f"{comp}_REVERSED", f"{comp}_RECALC",
                                        f"Recalculated to {upto.isoformat()}: {reason}")
                    pc.charged = q2(pc.charged - cut)
                    net -= cut
            pc.calculated_to = upto
            pc.rule = rule
    return net
