"""Write-off and recovery (WF-15, §11.6 examples 7 and 8, FR-ACC-003, RPT-30). Phase 7.

Write-off: the loan's remaining receivables (principal, accrued and due interest, fees, penalties) leave the active
portfolio. Any unapplied credit is first set against principal. Journal (allowance method, the default):
    Dr Allowance for loan losses (or Dr Write-off expense, direct method)   total
        Cr Loans receivable / Interest receivable / Fees and penalties receivable
    Dr Memo: written-off loans / Cr Memo contra                              total
Recovery: cash received on a written-off loan: Dr Cash / Cr Recoveries income, and the memo is reduced.
Collection continues after write-off (the case stays open); recoveries are receipts of kind RECOVERY.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ledger import Repayment, RepaymentAllocation
from app.models.servicing import CollectionCase, CollectionContact, PromiseToPay, WriteOff
from app.services import recognition as rec
from app.services import servicing as svc
from app.services.common import get_system_settings
from app.services.posting import cr, dr, q2

ZERO = Decimal("0.00")
DEFAULT_THRESHOLD_DAYS = 360
PARTS = (("principal", "principal_outstanding", "PRINCIPAL", "LOAN_PRINCIPAL"),
         ("interest_accrued", "interest_accrued", "INTEREST_ACCRUED", "INTEREST_RECEIVABLE"),
         ("interest_due", "interest_due", "INTEREST_DUE", "INTEREST_RECEIVABLE"),
         ("fees", "fees_outstanding", "FEE", "FEE_RECEIVABLE"),
         ("penalties", "penalties_outstanding", "PENALTY", "PENALTY_RECEIVABLE"))


async def settings(db: AsyncSession) -> dict:
    s = await get_system_settings(db)
    w = dict((s.extra or {}).get("write_off") or {})
    return {"method": (w.get("method") or "ALLOWANCE").upper()}


async def threshold_days(db: AsyncSession, ctx: svc.Ctx) -> int:
    """Product delinquency parameter write_off_days (FR-PRD-008, D-11)."""
    from app.services.lifecycle import product_version
    v = await product_version(db, ctx.loan)
    return int(((v.delinquency or {}) if v else {}).get("write_off_days") or DEFAULT_THRESHOLD_DAYS)


def outstanding(ctx: svc.Ctx) -> dict:
    out = {k: str(q2(getattr(ctx.bal, f))) for k, f, _, _ in PARTS}
    out["unapplied"] = str(q2(ctx.bal.unapplied))
    out["total"] = str(q2(sum((getattr(ctx.bal, f) for _, f, _, _ in PARTS), ZERO) - ctx.bal.unapplied))
    return out


async def collection_history(db: AsyncSession, loan_id) -> dict:
    """WF-15 step 2: the proposal carries the collection history."""
    case = (await db.execute(select(CollectionCase).where(CollectionCase.loan_id == loan_id)
                             .order_by(CollectionCase.opened_on.desc()))).scalars().first()
    contacts = (await db.execute(select(func.count(), func.max(CollectionContact.contacted_at))
                                 .where(CollectionContact.loan_id == loan_id))).one()
    by_outcome = dict((await db.execute(select(CollectionContact.outcome, func.count()).where(CollectionContact.loan_id == loan_id)
                                        .group_by(CollectionContact.outcome))).all())
    promises = dict((await db.execute(select(PromiseToPay.status, func.count()).where(PromiseToPay.loan_id == loan_id)
                                      .group_by(PromiseToPay.status))).all())
    last_pay = (await db.execute(select(func.max(Repayment.value_date)).where(
        Repayment.loan_id == loan_id, Repayment.status == "COMPLETED", Repayment.method != "UNAPPLIED"))).scalar_one()
    return {"case_opened_on": case.opened_on.isoformat() if case else None, "max_dpd": case.max_dpd if case else None,
            "escalation_level": case.escalation_level if case else None, "contacts": contacts[0] or 0,
            "last_contact_at": contacts[1].isoformat() if contacts[1] else None, "contacts_by_outcome": by_outcome,
            "promises": promises, "last_payment_date": last_pay.isoformat() if last_pay else None}


async def check(db: AsyncSession, ctx: svc.Ctx, on: date) -> dict:
    days = await threshold_days(db, ctx)
    dpd = svc.dpd(ctx.insts, on, tolerance=ctx.tolerance)
    return {"dpd": dpd, "threshold_days": days, "meets_criteria": dpd >= days, "outstanding": outstanding(ctx),
            "collection_history": await collection_history(db, ctx.loan.id), "method": (await settings(db))["method"]}


async def execute(ctx: svc.Ctx, wo: WriteOff, on: date) -> dict:
    """WF-15 step 4. Caller holds the loan lock, sets the status and audits."""
    await svc.accrue(ctx, on)
    await svc.bill_due(ctx, on)
    await svc.apply_unapplied(ctx, on)
    jlines = []
    # unapplied credit left over (more than is due) is set against principal first
    left = q2(ctx.bal.unapplied)
    offset = min(left, q2(ctx.bal.principal_outstanding))
    amounts: dict[str, Decimal] = {}
    for k, f, _, _ in PARTS:
        amounts[k] = q2(getattr(ctx.bal, f)) - (offset if k == "principal" else ZERO)
    total = q2(sum(amounts.values(), ZERO))
    debit_role = "LOAN_LOSS_ALLOWANCE" if wo.method == "ALLOWANCE" else "WRITE_OFF_EXPENSE"
    if offset > 0:
        jlines += [dr("UNAPPLIED", offset), cr("LOAN_PRINCIPAL", offset)]
    # income never recognised (held in suspense) is reversed out of suspense, not charged to the allowance (FR-ACC-006)
    held = await rec.suspense_balances(ctx)
    from_suspense = ZERO
    for comp, parts in (("INTEREST", ("interest_accrued", "interest_due")), ("FEE", ("fees",)), ("PENALTY", ("penalties",))):
        take = min(q2(sum((amounts[p] for p in parts), ZERO)), held.get(comp, ZERO))
        if take > 0:
            jlines.append(dr(rec.SUSPENSE[comp][0], take))
            from_suspense += take
    jlines.append(dr(debit_role, q2(total - from_suspense)))
    by_role: dict[str, Decimal] = {}
    for k, _, _, role in PARTS:
        by_role[role] = by_role.get(role, ZERO) + amounts[k]
    jlines += [cr(role, amt) for role, amt in by_role.items()]
    jlines += [dr("WRITTEN_OFF_MEMO", total), cr("WRITTEN_OFF_MEMO_CONTRA", total)]
    j = await ctx.journal(on, "WRITE_OFF", wo.id, f"Write-off {wo.number}", jlines)
    jid = j.id if j else None
    if offset > 0:
        ctx.txn("UNAPPLIED_OUT", "UNAPPLIED", -offset, on, "WRITE_OFF", wo.id, journal_id=jid, note="Unapplied credit set against principal")
        ctx.txn("UNAPPLIED_OFFSET", "PRINCIPAL", -offset, on, "WRITE_OFF", wo.id, journal_id=jid)
    for k, _, comp, _ in PARTS:
        if amounts[k]:
            ctx.txn("WRITE_OFF", comp, -amounts[k], on, "WRITE_OFF", wo.id, journal_id=jid, note=f"Write-off {wo.number}")
    if total:
        ctx.txn("WRITE_OFF", "WRITTEN_OFF", total, on, "WRITE_OFF", wo.id, journal_id=jid, note="Memo: written off, recoverable")
    await svc.snapshot(ctx, on)
    wo.amounts = {**{k: str(v) for k, v in amounts.items()}, "unapplied_offset": str(offset)}
    wo.total, wo.value_date, wo.journal_id = total, on, jid
    return {"total": str(total), "journal": j.number if j else None}


async def record_recovery(ctx: svc.Ctx, rep: Repayment) -> None:
    """§11.6 example 8. The receipt (kind RECOVERY) is created by the caller."""
    amt = q2(rep.amount)
    memo = min(amt, q2(ctx.bal.written_off))
    lines = [dr(rep.method, amt), cr("RECOVERY_INCOME", amt)]
    if memo > 0:
        lines += [dr("WRITTEN_OFF_MEMO_CONTRA", memo), cr("WRITTEN_OFF_MEMO", memo)]
    j = await ctx.journal(rep.value_date, "REPAYMENT", rep.id, f"Recovery {rep.receipt_no} on written-off loan", lines)
    jid = j.id if j else None
    if memo > 0:
        ctx.txn("RECOVERY", "WRITTEN_OFF", -memo, rep.value_date, "REPAYMENT", rep.id, journal_id=jid, note=f"Recovery {rep.receipt_no}")
    rep.allocations.append(RepaymentAllocation(installment_no=None, component="RECOVERY", amount=amt, created_by=ctx.user_id))
    rep.journal_id = jid
    ctx.bal.amount_received = q2(ctx.bal.amount_received + amt)


async def recovered(db: AsyncSession, loan_id) -> Decimal:
    v = (await db.execute(select(func.coalesce(func.sum(Repayment.amount), 0)).where(
        Repayment.loan_id == loan_id, Repayment.kind == "RECOVERY", Repayment.status == "COMPLETED"))).scalar_one()
    return q2(v)


async def latest(db: AsyncSession, loan_id) -> Optional[WriteOff]:
    return (await db.execute(select(WriteOff).where(WriteOff.loan_id == loan_id).order_by(WriteOff.created_at.desc()))).scalars().first()
