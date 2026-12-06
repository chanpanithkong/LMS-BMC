"""COLL (§6.15, WF-10): DPD buckets, PAR, collection cases with rule-based assignment, escalation and promise tracking.

Settings (system settings extra.collections): dpd_tolerance, buckets, par_thresholds, escalation_days,
contact_hours [start, end], max_contacts_per_day.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import Role, User
from app.models.ledger import LoanBalanceSnapshot, Repayment
from app.models.origination import Loan
from app.models.servicing import CollectionCase, PromiseToPay
from app.services import servicing as svc
from app.services.common import get_system_settings
from app.services.posting import q2

ZERO = Decimal("0.00")
DEFAULT_BUCKETS = [["CURRENT", 0, 0], ["1-30", 1, 30], ["31-60", 31, 60], ["61-90", 61, 90], [">90", 91, None]]
DEFAULT_PAR = [1, 7, 30, 60, 90]
DEFAULT_ESCALATION = [30, 60, 90]


async def config(db: AsyncSession) -> dict:
    s = await get_system_settings(db)
    c = dict((s.extra or {}).get("collections") or {})
    return {"dpd_tolerance": str(c.get("dpd_tolerance", "0")), "buckets": c.get("buckets") or DEFAULT_BUCKETS,
            "par_thresholds": c.get("par_thresholds") or DEFAULT_PAR, "escalation_days": c.get("escalation_days") or DEFAULT_ESCALATION,
            "contact_hours": c.get("contact_hours") or [7, 20], "max_contacts_per_day": int(c.get("max_contacts_per_day", 3)),
            "timezone_offset_hours": int(c.get("timezone_offset_hours", 7))}


def bucket_of(dpd: int, buckets=DEFAULT_BUCKETS) -> str:
    for label, lo, hi in buckets:
        if dpd >= lo and (hi is None or dpd <= hi):
            return label
    return buckets[-1][0]


def escalation_level(dpd: int, steps=DEFAULT_ESCALATION) -> int:
    return sum(1 for s in steps if dpd > s)


def par(rows: list[tuple[Decimal, int]], threshold: int) -> dict:
    """FR-COLL-010: PAR(n) = principal of loans with DPD > n ÷ total principal outstanding (active loans only)."""
    total = q2(sum((p for p, _ in rows), ZERO))
    at_risk = q2(sum((p for p, d in rows if d > threshold), ZERO))
    pct = (at_risk / total * 100).quantize(Decimal("0.01")) if total else Decimal("0.00")
    return {"threshold": threshold, "at_risk": str(at_risk), "outstanding": str(total), "par_pct": str(pct)}


async def _pick_collector(db: AsyncSession, branch_id: uuid.UUID) -> Optional[uuid.UUID]:
    """Rule-based assignment: the active collection officer of the branch with the fewest open cases."""
    role = (await db.execute(select(Role).where(Role.code == "COLLOFF"))).scalar_one_or_none()
    if not role:
        return None
    users = (await db.execute(select(User).where(User.role_id == role.id, User.is_active.is_(True), User.branch_id == branch_id)
                              .order_by(User.username))).scalars().all()
    if not users:
        return None
    load = dict((await db.execute(select(CollectionCase.assigned_to, func.count(CollectionCase.id))
                                  .where(CollectionCase.status == "OPEN").group_by(CollectionCase.assigned_to))).all())
    return min(users, key=lambda u: (load.get(u.id, 0), u.username)).id


async def open_case(db: AsyncSession, loan_id: uuid.UUID) -> Optional[CollectionCase]:
    return (await db.execute(select(CollectionCase).where(CollectionCase.loan_id == loan_id, CollectionCase.status == "OPEN"))).scalar_one_or_none()


async def refresh_case(ctx: svc.Ctx, d: date) -> Optional[CollectionCase]:
    """Open, update or close the loan's collection case from its DPD (EOD and after payments)."""
    from app.api.v1.notifications import notify

    cfg = await config(ctx.db)
    dpd = svc.dpd(ctx.insts, d, tolerance=ctx.tolerance)
    case = await open_case(ctx.db, ctx.loan.id)
    if dpd <= 0:
        if case:
            case.status, case.closed_on, case.close_reason, case.dpd, case.bucket = "CLOSED", d, "Loan is current", 0, "CURRENT"
        return case
    if case is None:
        case = CollectionCase(loan_id=ctx.loan.id, branch_id=ctx.loan.branch_id, status="OPEN", opened_on=d, dpd=dpd, max_dpd=dpd,
                              bucket=bucket_of(dpd, cfg["buckets"]), escalation_level=0, created_by=ctx.user_id)
        ctx.db.add(case)
        who = await _pick_collector(ctx.db, ctx.loan.branch_id)
        if who:
            case.assigned_to, case.assigned_at, case.assignment_mode = who, datetime.now(timezone.utc), "RULE"
            await notify(ctx.db, title=f"New overdue account {ctx.loan.account_no}", message=f"{dpd} days past due",
                         severity="WARNING", href="/collections", user_id=who, entity_type="Loan", entity_id=str(ctx.loan.id))
        await ctx.db.flush()
    case.dpd, case.max_dpd, case.bucket = dpd, max(case.max_dpd, dpd), bucket_of(dpd, cfg["buckets"])
    level = escalation_level(dpd, cfg["escalation_days"])
    if level > case.escalation_level:  # FR-COLL-008 escalation
        case.escalation_level = level
        await notify(ctx.db, title=f"Escalation level {level}: {ctx.loan.account_no}", message=f"{dpd} days past due",
                     severity="ERROR" if level >= 2 else "WARNING", href="/collections", role_code="BRMGR",
                     entity_type="Loan", entity_id=str(ctx.loan.id))
    return case


async def close_case(db: AsyncSession, loan_id: uuid.UUID, d: date, reason: str) -> None:
    case = await open_case(db, loan_id)
    if case:
        case.status, case.closed_on, case.close_reason, case.dpd, case.bucket = "CLOSED", d, reason, 0, "CURRENT"


async def paid_between(db: AsyncSession, loan_id: uuid.UUID, start: date, end: date) -> Decimal:
    v = (await db.execute(select(func.coalesce(func.sum(Repayment.amount), 0)).where(
        Repayment.loan_id == loan_id, Repayment.status == "COMPLETED", Repayment.method != "UNAPPLIED",
        Repayment.value_date >= start, Repayment.value_date <= end))).scalar_one()
    return q2(Decimal(str(v)))


async def evaluate_promises(db: AsyncSession, d: date, loan_id: Optional[uuid.UUID] = None) -> dict:
    """FR-COLL-006: kept when payments from the promise date to the promised date reach the amount; broken after."""
    from app.api.v1.notifications import notify

    stmt = select(PromiseToPay).where(PromiseToPay.status == "PENDING")
    if loan_id:
        stmt = stmt.where(PromiseToPay.loan_id == loan_id)
    kept = broken = 0
    for p in (await db.execute(stmt)).scalars().all():
        paid = await paid_between(db, p.loan_id, p.made_on, min(p.promised_date, d))
        p.paid_amount = paid
        if paid >= p.amount:
            p.status, p.evaluated_on = "KEPT", d
            kept += 1
        elif d > p.promised_date:
            p.status, p.evaluated_on = "BROKEN", d
            broken += 1
            case = await open_case(db, p.loan_id)
            loan = (await db.execute(select(Loan).where(Loan.id == p.loan_id))).scalar_one()
            await notify(db, title=f"Promise broken: {loan.account_no}", message=f"Promised {p.amount} {p.currency} by {p.promised_date}; paid {paid}",
                         severity="WARNING", href="/collections", user_id=case.assigned_to if case and case.assigned_to else None,
                         role_code=None if case and case.assigned_to else "BRMGR", entity_type="Loan", entity_id=str(p.loan_id))
    return {"kept": kept, "broken": broken}


async def follow_ups_due(db: AsyncSession, d: date) -> int:
    """Follow-up reminders to the assigned officer (FR-COLL-007)."""
    from app.api.v1.notifications import notify

    n = 0
    for c in (await db.execute(select(CollectionCase).where(CollectionCase.status == "OPEN", CollectionCase.next_follow_up == d))).scalars().all():
        loan = (await db.execute(select(Loan).where(Loan.id == c.loan_id))).scalar_one()
        await notify(db, title=f"Follow-up due today: {loan.account_no}", message=f"{c.dpd} days past due", severity="INFO",
                     href="/collections", user_id=c.assigned_to, role_code=None if c.assigned_to else "BRMGR",
                     entity_type="Loan", entity_id=str(c.loan_id))
        n += 1
    return n


async def portfolio_rows(db: AsyncSession, as_of: date, branch_id: Optional[uuid.UUID] = None) -> list[tuple]:
    """(loan, principal outstanding, dpd) per loan for a date: snapshots when EOD has run for it, else the live cache."""
    from app.models.ledger import LoanBalance

    loans = {l.id: l for l in (await db.execute(select(Loan).where(Loan.status.in_(("ACTIVE", "CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT")),
                                                                    *( [Loan.branch_id == branch_id] if branch_id else [])))).scalars().all()}
    snaps = {s.loan_id: s for s in (await db.execute(select(LoanBalanceSnapshot).where(LoanBalanceSnapshot.business_date == as_of))).scalars().all()}
    out = []
    tol = await svc.dpd_tolerance(db)
    for lid, loan in loans.items():
        if lid in snaps:
            s = snaps[lid]
            if s.principal_outstanding > 0:
                out.append((loan, q2(s.principal_outstanding), s.dpd))
        else:
            bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == lid))).scalar_one_or_none()
            if not bal:
                continue
            ctx = await svc.load_ctx(db, loan, None)
            if as_of >= date.today():
                if loan.status == "ACTIVE" and bal.principal_outstanding > 0:
                    out.append((loan, q2(bal.principal_outstanding), svc.dpd(ctx.insts, as_of, tolerance=tol)))
            else:  # no snapshot for that date: recompute from the ledger (FR-LOAN-006)
                b = await svc.balances_as_of(ctx, as_of)
                if Decimal(b["principal_outstanding"]) > 0:
                    out.append((loan, q2(Decimal(b["principal_outstanding"])), int(b["dpd"])))
    return out
