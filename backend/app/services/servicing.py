"""Loan servicing core (§11): ledger writes, balance cache, accrual and billing, waterfall allocation, unapplied funds,
payment reversal with re-allocation, as-of balances, DPD and the reconciliation chain (§11.8).

Every function here works inside the caller's database transaction and never commits (BR-ACC-001, BR-PAY-001).
"""
import asyncio
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional
import uuid

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounting import GLAccount, JournalEntry, JournalLine
from app.models.ledger import (
    DEFAULT_WATERFALL, LoanBalance, LoanBalanceSnapshot, LoanInstallment, LoanTransaction, Repayment, RepaymentAllocation,
)
from app.models.origination import Loan
from app.models.products import LoanProductVersion
from app.services.common import next_document_number
from app.services.posting import Line, cr, dr, post_journal, q2, resolve_account, reverse_journal
from app.services.recognition import charge_income_role, interest_income_role, release_lines

ZERO = Decimal("0.00")
COMPONENT_FIELD = {"PRINCIPAL": "principal_outstanding", "INTEREST_ACCRUED": "interest_accrued", "INTEREST_DUE": "interest_due",
                   "FEE": "fees_outstanding", "PENALTY": "penalties_outstanding", "UNAPPLIED": "unapplied",
                   "WRITTEN_OFF": "written_off"}
# Waterfall component -> (installment amount field, paid field, ledger component, receivable posting role)
ALLOC = {"PENALTY": ("penalty", "penalty_paid", "PENALTY", "PENALTY_RECEIVABLE"),
         "FEE": ("fee", "fee_paid", "FEE", "FEE_RECEIVABLE"),
         "INTEREST": ("interest", "interest_paid", "INTEREST_DUE", "INTEREST_RECEIVABLE"),
         "PRINCIPAL": ("principal", "principal_paid", "PRINCIPAL", "LOAN_PRINCIPAL")}

# FR-PAY-012: payments on one loan are serialised. Row locks (SELECT ... FOR UPDATE) cover PostgreSQL across workers;
# this in-process lock also covers SQLite, which has no row locks.
_locks: dict[uuid.UUID, asyncio.Lock] = defaultdict(asyncio.Lock)


def loan_lock(loan_id: uuid.UUID) -> asyncio.Lock:
    return _locks[loan_id]


async def lock_loan(db: AsyncSession, loan_id: uuid.UUID) -> Loan:
    return (await db.execute(select(Loan).where(Loan.id == loan_id).with_for_update())).scalar_one()


async def product_id_of(db: AsyncSession, loan: Loan) -> Optional[uuid.UUID]:
    v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == loan.product_version_id))).scalar_one_or_none()
    return v.product_id if v else None


class Ctx:
    """Everything a servicing step needs for one loan."""

    def __init__(self, db: AsyncSession, loan: Loan, bal: LoanBalance, insts: list[LoanInstallment],
                 user_id: Optional[uuid.UUID], product_id: Optional[uuid.UUID]):
        self.db, self.loan, self.bal, self.insts, self.user_id, self.product_id = db, loan, bal, insts, user_id, product_id
        self.tolerance = ZERO  # DPD tolerance (FR-COLL-002), set by load_ctx from settings
        self.policy: dict = {}  # recognition policy, set by load_ctx

    def inst(self, no: Optional[int]) -> Optional[LoanInstallment]:
        return next((i for i in self.insts if i.no == no), None)

    async def journal(self, value_date: date, source_type: str, source_id, description: str, lines: list[Line]):
        return await post_journal(self.db, user_id=self.user_id, value_date=value_date, currency=self.loan.currency,
                                  source_type=source_type, source_id=source_id, loan_id=self.loan.id,
                                  branch_id=self.loan.branch_id, product_id=self.product_id,
                                  description=f"{self.loan.account_no}: {description}", lines=lines)

    def txn(self, txn_type: str, component: str, amount: Decimal, value_date: date, source_type: str, source_id=None,
            installment_no: Optional[int] = None, journal_id=None, reversal_of_id=None, note: Optional[str] = None) -> LoanTransaction:
        amount = q2(amount)
        self.bal.last_seq += 1
        t = LoanTransaction(loan_id=self.loan.id, seq=self.bal.last_seq, txn_type=txn_type, component=component, amount=amount,
                            currency=self.loan.currency, value_date=value_date, posting_date=date.today(),
                            installment_no=installment_no, source_type=source_type, source_id=source_id,
                            reversal_of_id=reversal_of_id, journal_id=journal_id, note=note, created_by=self.user_id)
        self.db.add(t)
        field = COMPONENT_FIELD[component]
        setattr(self.bal, field, q2(getattr(self.bal, field) + amount))
        if component == "PRINCIPAL" and (txn_type == "DISBURSEMENT" or (txn_type == "REVERSAL" and source_type == "DISBURSEMENT")):
            self.bal.principal_disbursed = q2(self.bal.principal_disbursed + amount)
        return t


async def load_ctx(db: AsyncSession, loan: Loan, user_id: Optional[uuid.UUID]) -> Ctx:
    bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan.id))).scalar_one()
    insts = list((await db.execute(select(LoanInstallment).where(LoanInstallment.loan_id == loan.id,
                                                                 LoanInstallment.schedule_version == bal.schedule_version)
                                   .order_by(LoanInstallment.no))).scalars().all())
    from app.services.common import get_system_settings
    from app.services.recognition import policy_from
    ctx = Ctx(db, loan, bal, insts, user_id, await product_id_of(db, loan))
    extra = (await get_system_settings(db)).extra or {}
    ctx.tolerance = q2(Decimal(str((extra.get("collections") or {}).get("dpd_tolerance", "0"))))
    ctx.policy = policy_from(extra)  # recognition policy (FR-ACC-006, FR-PEN-009)
    return ctx


async def dpd_tolerance(db: AsyncSession) -> Decimal:
    from app.services.common import get_system_settings
    s = await get_system_settings(db)
    return q2(Decimal(str(((s.extra or {}).get("collections") or {}).get("dpd_tolerance", "0"))))


# ----------------------------------------------------------------------------- accrual and billing (WF-10 steps 2-3)
async def accrue(ctx: Ctx, to_date: date) -> Decimal:
    """Accrue each unbilled installment's contractual interest pro rata over its period up to to_date.
    Billing later trues up any rounding difference so accrued + due always equals scheduled interest."""
    total = ZERO
    rows = []
    for i in ctx.insts:
        if i.billed or i.period_start >= to_date:
            continue
        length = max((i.due_date - i.period_start).days, 1)
        elapsed = min(max((min(to_date, i.due_date) - i.period_start).days, 0), length)
        target = q2((i.interest - i.carried_interest) * elapsed / length)
        delta = q2(target - i.interest_accrued)
        if delta:
            i.interest_accrued = target
            rows.append((i.no, delta))
            total += delta
    if rows:
        inc = interest_income_role(ctx)
        j = await ctx.journal(to_date, "ACCRUAL", None, f"Interest accrual to {to_date.isoformat()}",
                              [dr("INTEREST_RECEIVABLE", total), cr(inc, total)] if total > 0
                              else [dr(inc, -total), cr("INTEREST_RECEIVABLE", -total)])
        for no, delta in rows:
            ctx.txn("INTEREST_ACCRUED", "INTEREST_ACCRUED", delta, to_date, "ACCRUAL", installment_no=no, journal_id=j.id if j else None)
    if ctx.bal.accrued_to is None or to_date > ctx.bal.accrued_to:
        ctx.bal.accrued_to = to_date
    return total


async def bill_due(ctx: Ctx, up_to: date) -> int:
    """Installments whose due date has come: scheduled interest moves from accrued to due (§11.1 INTEREST_DUE)."""
    n = 0
    for i in ctx.insts:
        if i.billed or i.due_date > up_to:
            continue
        accrued, scheduled = q2(i.interest_accrued), q2(i.interest - i.carried_interest)
        diff = scheduled - accrued
        j = None
        if diff:
            inc = interest_income_role(ctx)
            j = await ctx.journal(i.due_date, "BILLING", None, f"Interest billed for installment {i.no} (accrual true-up)",
                                  [dr("INTEREST_RECEIVABLE", diff), cr(inc, diff)] if diff > 0
                                  else [dr(inc, -diff), cr("INTEREST_RECEIVABLE", -diff)])
        jid = j.id if j else None
        if accrued:
            ctx.txn("INTEREST_DUE", "INTEREST_ACCRUED", -accrued, i.due_date, "BILLING", installment_no=i.no, journal_id=jid)
        if scheduled:
            ctx.txn("INTEREST_DUE", "INTEREST_DUE", scheduled, i.due_date, "BILLING", installment_no=i.no, journal_id=jid)
        i.billed = True
        n += 1
    return n


async def charge(ctx: Ctx, no: int, component: str, amount: Decimal, value_date: date, reason: str,
                 code: Optional[str] = None) -> None:
    """Fee or penalty charged against an installment. `code` selects the fee recognition treatment (FR-PEN-009)."""
    i = ctx.inst(no)
    income = charge_income_role(ctx, component, code)
    if component == "FEE":
        i.fee = q2(i.fee + amount)
        lines = [dr("FEE_RECEIVABLE", amount), cr(income, amount)]
    else:
        i.penalty = q2(i.penalty + amount)
        lines = [dr("PENALTY_RECEIVABLE", amount), cr(income, amount)]
    j = await ctx.journal(value_date, f"{component}_CHARGE", None, f"{component.title()} charged on installment {no}: {reason}", lines)
    ctx.txn(f"{component}_CHARGED", component, amount, value_date, f"{component}_CHARGE", installment_no=no, journal_id=j.id, note=reason)


# ----------------------------------------------------------------------------- waterfall (§11.2, BR-PAY-002/003)
def unpaid(i: LoanInstallment, comp: str) -> Decimal:
    amt, paid, _, _ = ALLOC[comp]
    return q2(getattr(i, amt) - getattr(i, paid))


def due_items(ctx: Ctx, as_of: date) -> list[LoanInstallment]:
    order = ctx.bal.waterfall.get("installments", "OLDEST_FIRST")
    items = [i for i in ctx.insts if i.billed and i.due_date <= as_of]
    items.sort(key=lambda i: i.due_date, reverse=(order == "NEWEST_FIRST"))
    return items


def total_due(ctx: Ctx, as_of: date) -> Decimal:
    return q2(sum((unpaid(i, c) for i in due_items(ctx, as_of) for c in ALLOC), ZERO))


def allocate(ctx: Ctx, amount: Decimal, as_of: date) -> tuple[list[tuple[int, str, Decimal]], Decimal]:
    """Pure allocation: [(installment_no, component, amount)], unapplied remainder."""
    comps = ctx.bal.waterfall.get("components") or DEFAULT_WATERFALL["components"]
    scope = ctx.bal.waterfall.get("scope", "PER_INSTALLMENT")
    left = q2(amount)
    out: list[tuple[int, str, Decimal]] = []
    items = due_items(ctx, as_of)
    order = ([(i, c) for i in items for c in comps] if scope == "PER_INSTALLMENT"
             else [(i, c) for c in comps for i in items])
    for i, c in order:
        if left <= 0:
            break
        take = min(unpaid(i, c), left)
        if take > 0:
            out.append((i.no, c, take))
            left = q2(left - take)
    return out, left


async def apply_payment(ctx: Ctx, rep: Repayment) -> None:
    """Allocate a repayment, write allocations, ledger rows and one balanced journal (§11.3)."""
    plan, left = allocate(ctx, rep.amount, rep.value_date)
    internal = rep.method == "UNAPPLIED"
    if internal and left > 0:  # internal application never exceeds what is due
        plan_total = q2(rep.amount - left)
        rep.amount, left = plan_total, ZERO
    lines: list[Line] = [dr("UNAPPLIED" if internal else rep.method, rep.amount)]
    by_role: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for no, comp, amt in plan:
        by_role[ALLOC[comp][3]] += amt
    for role, amt in by_role.items():
        lines.append(cr(role, amt))
    if left > 0:
        lines.append(cr("UNAPPLIED", left))
    # recognition: what was held in suspense becomes income as it is collected (FR-ACC-006, FR-PEN-009)
    lines += await release_lines(ctx, {comp: by_role.get(ALLOC[comp][3], ZERO) for comp in ("INTEREST", "FEE", "PENALTY")})
    j = await ctx.journal(rep.value_date, "REPAYMENT", rep.id,
                          f"{'Unapplied funds applied' if internal else 'Repayment'} {rep.receipt_no}", lines)
    jid = j.id if j else None
    if internal:
        ctx.txn("UNAPPLIED_OUT", "UNAPPLIED", -rep.amount, rep.value_date, "REPAYMENT", rep.id, journal_id=jid)
    for no, comp, amt in plan:
        i = ctx.inst(no)
        _, paid, ledger_comp, _ = ALLOC[comp]
        setattr(i, paid, q2(getattr(i, paid) + amt))
        ctx.txn("REPAYMENT_ALLOCATION", ledger_comp, -amt, rep.value_date, "REPAYMENT", rep.id, installment_no=no, journal_id=jid)
        rep.allocations.append(RepaymentAllocation(installment_no=no, component=comp, amount=amt, created_by=ctx.user_id))
        if comp == "INTEREST":
            ctx.bal.interest_paid = q2(ctx.bal.interest_paid + amt)
    if left > 0:
        ctx.txn("UNAPPLIED_IN", "UNAPPLIED", left, rep.value_date, "REPAYMENT", rep.id, journal_id=jid)
        rep.allocations.append(RepaymentAllocation(installment_no=None, component="UNAPPLIED", amount=left, created_by=ctx.user_id))
    rep.unapplied_amount = left
    rep.journal_id = jid
    if not internal:
        ctx.bal.amount_received = q2(ctx.bal.amount_received + rep.amount)


async def unapply_payment(ctx: Ctx, rep: Repayment, reason: str) -> None:
    """Mirror every live ledger row of a repayment, release its installment allocations and reverse its journal."""
    rows = (await ctx.db.execute(select(LoanTransaction).where(LoanTransaction.source_id == rep.id,
                                                               LoanTransaction.source_type == "REPAYMENT"))).scalars().all()
    reversed_ids = {r.reversal_of_id for r in rows if r.reversal_of_id}
    rev = await reverse_journal(ctx.db, rep.journal_id, user_id=ctx.user_id, reason=reason, source_type="REPAYMENT_REVERSAL")
    for r in rows:
        if r.reversal_of_id or r.id in reversed_ids:
            continue
        ctx.txn("REVERSAL", r.component, -r.amount, r.value_date, "REPAYMENT", rep.id, installment_no=r.installment_no,
                journal_id=rev.id if rev else None, reversal_of_id=r.id, note=reason[:300])
    await ctx.db.refresh(rep, attribute_names=["allocations"])
    for a in rep.allocations:
        if a.reversed:
            continue
        a.reversed = True
        if a.component in ALLOC and a.installment_no is not None:
            i = ctx.inst(a.installment_no)
            paid = ALLOC[a.component][1]
            setattr(i, paid, q2(getattr(i, paid) - a.amount))
            if a.component == "INTEREST":
                ctx.bal.interest_paid = q2(ctx.bal.interest_paid - a.amount)
    if rep.method != "UNAPPLIED":
        ctx.bal.amount_received = q2(ctx.bal.amount_received - rep.amount)
    rep.journal_id = None


async def apply_unapplied(ctx: Ctx, as_of: date) -> Optional[Repayment]:
    """Held unapplied funds settle amounts as they fall due (advance rule HOLD_UNAPPLIED, FR-PAY-005)."""
    if ctx.bal.unapplied <= 0:
        return None
    due = total_due(ctx, as_of)
    if due <= 0:
        return None
    amt = min(ctx.bal.unapplied, due)
    rep = Repayment(receipt_no=await next_document_number(ctx.db, "UNAPPLIED_APPLY", "UAP"), loan_id=ctx.loan.id,
                    branch_id=ctx.loan.branch_id, amount=amt, currency=ctx.loan.currency, method="UNAPPLIED",
                    value_date=as_of, status="COMPLETED", created_by=ctx.user_id, note="Unapplied funds applied to amounts due")
    ctx.db.add(rep)
    await ctx.db.flush()
    await ctx.db.refresh(rep, attribute_names=["allocations"])
    await apply_payment(ctx, rep)
    return rep


async def reverse_repayment(ctx: Ctx, rep: Repayment, reason: str) -> list[str]:
    """WF-09: reverse a payment; later payments are re-allocated in value-date order (§11.7). Returns receipts re-allocated."""
    if rep.kind == "RECOVERY":  # recoveries on a written-off loan touch only the memo and recoveries income
        await unapply_payment(ctx, rep, reason)
        rep.status, rep.reversed_at = "REVERSED", _now()
        return []
    later = [r for r in (await ctx.db.execute(select(Repayment).where(Repayment.loan_id == ctx.loan.id, Repayment.status == "COMPLETED",
                                                                      Repayment.id != rep.id))).scalars().all()
             if (r.value_date, r.created_at) > (rep.value_date, rep.created_at)]
    later.sort(key=lambda r: (r.value_date, r.created_at))
    for r in reversed(later):
        await unapply_payment(ctx, r, f"Re-allocation after reversal of {rep.receipt_no}")
    await unapply_payment(ctx, rep, reason)
    rep.status, rep.reversed_at = "REVERSED", _now()
    redone = []
    for r in later:
        if r.method == "UNAPPLIED":
            r.status = "SUPERSEDED"
            continue
        await apply_unapplied(ctx, r.value_date)
        await ctx.db.refresh(r, attribute_names=["allocations"])
        await apply_payment(ctx, r)
        redone.append(r.receipt_no)
    await apply_unapplied(ctx, date.today())
    return redone


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- balances (§11.4, §11.5)
def dpd(insts: list[LoanInstallment], as_of: date, paid_override: Optional[dict] = None, tolerance: Decimal = ZERO) -> int:
    """FR-COLL-002: reporting date minus the due date of the oldest installment with unpaid principal + interest above
    the configured tolerance (settings extra.collections.dpd_tolerance)."""
    for i in sorted(insts, key=lambda x: x.due_date):
        if i.due_date > as_of:
            break
        p_paid = paid_override[(i.no, "PRINCIPAL")] if paid_override is not None else i.principal_paid
        i_paid = paid_override[(i.no, "INTEREST")] if paid_override is not None else i.interest_paid
        if q2(i.principal - p_paid) + q2(i.interest - i_paid) > tolerance:
            return (as_of - i.due_date).days
    return 0


def amount_overdue(insts: list[LoanInstallment], as_of: date) -> Decimal:
    return q2(sum((unpaid(i, c) for i in insts if i.due_date < as_of for c in ALLOC), ZERO))


def cache_view(ctx: Ctx, as_of: Optional[date] = None) -> dict:
    d = as_of or date.today()
    due_today = q2(sum((unpaid(i, c) for i in ctx.insts if i.billed and i.due_date <= d for c in ALLOC), ZERO))
    nxt = next((i for i in ctx.insts if q2(i.principal - i.principal_paid) + q2(i.interest - i.interest_paid) > 0 and i.due_date >= d), None)
    b = ctx.bal
    return {
        "as_of": d.isoformat(), "currency": b.currency, "contractual_principal": str(ctx.loan.principal),
        "principal_disbursed": str(b.principal_disbursed), "principal_outstanding": str(b.principal_outstanding),
        "interest_accrued": str(b.interest_accrued), "interest_due": str(b.interest_due), "interest_paid": str(b.interest_paid),
        "fees_outstanding": str(b.fees_outstanding), "penalties_outstanding": str(b.penalties_outstanding),
        "unapplied": str(b.unapplied), "amount_received": str(b.amount_received),
        "amount_overdue": str(amount_overdue(ctx.insts, d)), "total_due": str(due_today),
        "payoff_estimate": str(q2(b.principal_outstanding + b.interest_accrued + b.interest_due + b.fees_outstanding
                                  + b.penalties_outstanding - b.unapplied)),
        "dpd": dpd(ctx.insts, d, tolerance=ctx.tolerance), "accrued_to": b.accrued_to.isoformat() if b.accrued_to else None,
        "next_installment": {"no": nxt.no, "due_date": nxt.due_date.isoformat(),
                             "amount": str(q2(nxt.principal + nxt.interest - nxt.principal_paid - nxt.interest_paid))} if nxt else None,
        "waterfall": b.waterfall,
    }


async def balances_as_of(ctx: Ctx, as_of: date) -> dict:
    """FR-LOAN-006: recomputed from ledger rows with value date <= as_of (never from the cache)."""
    rows = (await ctx.db.execute(select(LoanTransaction.component, LoanTransaction.txn_type, LoanTransaction.source_type,
                                        func.sum(LoanTransaction.amount))
                                 .where(LoanTransaction.loan_id == ctx.loan.id, LoanTransaction.value_date <= as_of)
                                 .group_by(LoanTransaction.component, LoanTransaction.txn_type, LoanTransaction.source_type))).all()
    comp: dict[str, Decimal] = defaultdict(lambda: ZERO)
    disbursed = ZERO
    for c, t, s, amt in rows:
        comp[c] += q2(amt)
        if c == "PRINCIPAL" and (t == "DISBURSEMENT" or (t == "REVERSAL" and s == "DISBURSEMENT")):
            disbursed += q2(amt)
    allocs = (await ctx.db.execute(select(RepaymentAllocation.installment_no, RepaymentAllocation.component, func.sum(RepaymentAllocation.amount))
                                   .join(Repayment, Repayment.id == RepaymentAllocation.repayment_id)
                                   .where(Repayment.loan_id == ctx.loan.id, Repayment.value_date <= as_of,
                                          RepaymentAllocation.reversed.is_(False))
                                   .group_by(RepaymentAllocation.installment_no, RepaymentAllocation.component))).all()
    paid: dict = defaultdict(lambda: ZERO)
    for no, c, amt in allocs:
        paid[(no, c)] += q2(amt)
    received = (await ctx.db.execute(select(func.coalesce(func.sum(Repayment.amount), 0)).where(
        Repayment.loan_id == ctx.loan.id, Repayment.value_date <= as_of, Repayment.status == "COMPLETED",
        Repayment.method != "UNAPPLIED"))).scalar_one()
    overdue = q2(sum((q2(getattr(i, ALLOC[c][0])) - paid[(i.no, c)] for i in ctx.insts if i.due_date < as_of
                      for c in ("PRINCIPAL", "INTEREST")), ZERO))
    return {
        "as_of": as_of.isoformat(), "currency": ctx.loan.currency, "contractual_principal": str(ctx.loan.principal),
        "principal_disbursed": str(q2(disbursed)), "principal_outstanding": str(q2(comp["PRINCIPAL"])),
        "interest_accrued": str(q2(comp["INTEREST_ACCRUED"])), "interest_due": str(q2(comp["INTEREST_DUE"])),
        "interest_paid": str(q2(sum((v for (n, c), v in paid.items() if c == "INTEREST"), ZERO))),
        "fees_outstanding": str(q2(comp["FEE"])), "penalties_outstanding": str(q2(comp["PENALTY"])),
        "unapplied": str(q2(comp["UNAPPLIED"])), "amount_received": str(q2(received)),
        "amount_overdue": str(overdue), "dpd": dpd(ctx.insts, as_of, paid, ctx.tolerance), "source": "ledger",
    }


async def snapshot(ctx: Ctx, business_date: date) -> None:
    b = ctx.bal
    snap = (await ctx.db.execute(select(LoanBalanceSnapshot).where(LoanBalanceSnapshot.loan_id == ctx.loan.id,
                                                                   LoanBalanceSnapshot.business_date == business_date))).scalar_one_or_none()
    if snap is None:
        snap = LoanBalanceSnapshot(loan_id=ctx.loan.id, business_date=business_date, branch_id=ctx.loan.branch_id, currency=b.currency,
                                   principal_outstanding=ZERO, interest_accrued=ZERO, interest_due=ZERO, fees_outstanding=ZERO,
                                   penalties_outstanding=ZERO, unapplied=ZERO, amount_overdue=ZERO)
        ctx.db.add(snap)
    snap.principal_outstanding, snap.interest_accrued, snap.interest_due = b.principal_outstanding, b.interest_accrued, b.interest_due
    snap.fees_outstanding, snap.penalties_outstanding, snap.unapplied = b.fees_outstanding, b.penalties_outstanding, b.unapplied
    snap.amount_overdue, snap.dpd = amount_overdue(ctx.insts, business_date + timedelta(days=1)),         dpd(ctx.insts, business_date, tolerance=ctx.tolerance)


# ----------------------------------------------------------------------------- reconciliation chain (§11.8)
RECON_COMPONENTS = [("LOAN_PRINCIPAL", ("principal_outstanding",)), ("INTEREST_RECEIVABLE", ("interest_accrued", "interest_due")),
                    ("FEE_RECEIVABLE", ("fees_outstanding",)), ("PENALTY_RECEIVABLE", ("penalties_outstanding",)),
                    ("UNAPPLIED", ("unapplied",)), ("WRITTEN_OFF_MEMO", ("written_off",))]


async def reconcile(db: AsyncSession) -> dict:
    """Loan subledger vs GL control accounts (FR-ACC-013, FR-LOAN-010) and balance cache vs ledger (BR-LOAN-002)."""
    loans = {l.id: l for l in (await db.execute(select(Loan))).scalars().all()}
    bals = (await db.execute(select(LoanBalance))).scalars().all()
    pids: dict = {}
    expected: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    roles_by_code: dict[str, set] = defaultdict(set)
    missing: set[str] = set()
    for b in bals:
        loan = loans[b.loan_id]
        if loan.product_version_id not in pids:
            pids[loan.product_version_id] = await product_id_of(db, loan)
        for key, fields in RECON_COMPONENTS:
            amount = q2(sum((getattr(b, f) for f in fields), ZERO))
            try:
                code = await resolve_account(db, key, pids[loan.product_version_id], loan.branch_id)
            except Exception:
                if amount:
                    missing.add(key)
                continue
            roles_by_code[code].add(key)
            expected[(code, b.currency)] += amount
    gl_rows = (await db.execute(select(JournalLine.account_code, JournalEntry.currency, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
                                .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                                .where(JournalEntry.status.in_(("POSTED", "REVERSED")), JournalLine.account_code.in_(list(roles_by_code) or ["-"]))
                                .group_by(JournalLine.account_code, JournalEntry.currency))).all()
    types = {a.code: a.account_type for a in (await db.execute(select(GLAccount))).scalars().all()}
    gl: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for code, cur, d, c in gl_rows:
        bal = q2(d) - q2(c)
        gl[(code, cur)] = bal if types.get(code) in ("ASSET", "EXPENSE", "MEMO") else -bal
    items = []
    for key in sorted(set(expected) | set(gl)):
        code, cur = key
        diff = q2(gl[key] - expected[key])
        items.append({"account_code": code, "roles": sorted(roles_by_code[code]), "currency": cur,
                      "subledger": str(q2(expected[key])), "general_ledger": str(q2(gl[key])), "difference": str(diff)})
    # Cache vs ledger
    sums = (await db.execute(select(LoanTransaction.loan_id, LoanTransaction.component, func.sum(LoanTransaction.amount))
                             .group_by(LoanTransaction.loan_id, LoanTransaction.component))).all()
    led: dict = defaultdict(lambda: ZERO)
    for lid, c, amt in sums:
        led[(lid, c)] = q2(amt)
    cache_diffs = []
    for b in bals:
        for c, f in COMPONENT_FIELD.items():
            if q2(getattr(b, f)) != led[(b.loan_id, c)]:
                cache_diffs.append({"loan": loans[b.loan_id].account_no, "component": c, "cache": str(getattr(b, f)),
                                    "ledger": str(led[(b.loan_id, c)])})
    ok_ = all(Decimal(i["difference"]) == 0 for i in items) and not cache_diffs and not missing
    return {"balanced": ok_, "control_accounts": items, "cache_differences": cache_diffs, "missing_mappings": sorted(missing),
            "loans": len(bals)}
