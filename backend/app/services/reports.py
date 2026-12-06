"""RPT (§18, FR-RPT-001..005): the report catalogue RPT-01..RPT-30, RPT-38 and RPT-42.

Each report function returns {columns, rows, totals, notes}. The router adds the report definition, parameters, the
as-of time and the "management report" label, applies branch scope and logs exports. Money is reported per currency
(parameter `currency`, default USD) so totals never mix currencies.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable, Optional
import uuid

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounting import GLAccount, JournalEntry, JournalLine
from app.models.auth import AuditLog, Branch, User
from app.models.borrowers import Borrower
from app.models.ledger import (
    CashierSession, Disbursement, LoanBalance, LoanBalanceSnapshot, LoanInstallment, LoanTransaction, Repayment, RepaymentAllocation,
)
from app.models.origination import CreditAssessment, Loan, LoanApplication, LoanStatusHistory
from app.models.products import LoanProduct, LoanProductVersion
from app.models.servicing import ChargeWaiver, CollectionCase, CollectionContact, LoanModification, PromiseToPay
from app.services import collections as coll
from app.services import servicing as svc
from app.services.posting import q2

ZERO = Decimal("0.00")
DEBIT_NORMAL = ("ASSET", "EXPENSE", "MEMO")


@dataclass
class P:
    as_of: date
    date_from: date
    date_to: date
    currency: str = "USD"
    branch_id: Optional[uuid.UUID] = None
    product_id: Optional[uuid.UUID] = None
    officer_id: Optional[uuid.UUID] = None
    loan_id: Optional[uuid.UUID] = None
    status: Optional[str] = None
    account_code: Optional[str] = None
    compare_date: Optional[date] = None
    thresholds: list = field(default_factory=lambda: [1, 7, 30, 60, 90])


@dataclass
class ReportDef:
    code: str
    title: str
    title_km: str
    group: str
    roles: tuple
    params: tuple
    description: str
    personal: bool
    fn: Callable[[AsyncSession, P], Awaitable[dict]]


REGISTRY: dict[str, ReportDef] = {}
OVERSIGHT = ("OWNER", "AUDITOR", "SUPER_ADMIN")


def report(code, title, title_km, group, roles, params, description, personal=False):
    def deco(fn):
        REGISTRY[code] = ReportDef(code, title, title_km, group, tuple(roles), tuple(params), description, personal, fn)
        return fn
    return deco


def col(key, label, kind="text"):
    return {"key": key, "label": label, "type": kind}


def s(v) -> str:
    return str(q2(v)) if isinstance(v, Decimal) else str(v)


def pct(a: Decimal, b: Decimal) -> str:
    return str((Decimal(a) / Decimal(b) * 100).quantize(Decimal("0.01"))) if b else "0.00"


def sum_rows(rows, keys) -> dict:
    return {k: s(q2(sum((Decimal(r[k]) for r in rows if r.get(k) not in (None, "")), ZERO))) for k in keys}


# ----------------------------------------------------------------------------- shared lookups
async def lookups(db: AsyncSession) -> dict:
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    branches = {b.id: b for b in (await db.execute(select(Branch))).scalars().all()}
    versions = {v.id: v for v in (await db.execute(select(LoanProductVersion))).scalars().all()}
    products = {p.id: p for p in (await db.execute(select(LoanProduct))).scalars().all()}
    apps = {a.id: a for a in (await db.execute(select(LoanApplication))).scalars().all()}
    return {"users": users, "branches": branches, "versions": versions, "products": products, "apps": apps}


def officer_of(lk: dict, loan: Loan) -> Optional[uuid.UUID]:
    a = lk["apps"].get(loan.application_id)
    return a.created_by if a else loan.created_by


def product_of(lk: dict, loan: Loan):
    v = lk["versions"].get(loan.product_version_id)
    return lk["products"].get(v.product_id) if v else None


async def positions(db: AsyncSession, p: P, as_of: Optional[date] = None) -> list[dict]:
    """Per-loan position at a date: snapshot when EOD ran for it, the ledger for other past dates, the cache for today."""
    d = as_of or p.as_of
    lk = await lookups(db)
    stmt = select(Loan, Borrower).join(Borrower, Borrower.id == Loan.borrower_id).where(Loan.currency == p.currency,
                                                                                        Loan.status != "WRITTEN_OFF")
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    rows = (await db.execute(stmt)).all()
    snaps = {x.loan_id: x for x in (await db.execute(select(LoanBalanceSnapshot).where(LoanBalanceSnapshot.business_date == d))).scalars().all()}
    bals = {b.loan_id: b for b in (await db.execute(select(LoanBalance))).scalars().all()}
    tol = await svc.dpd_tolerance(db)
    out = []
    today = date.today()
    for loan, b in rows:
        if loan.id not in bals:
            continue
        prod = product_of(lk, loan)
        if p.product_id and (not prod or prod.id != p.product_id):
            continue
        off = officer_of(lk, loan)
        if p.officer_id and off != p.officer_id:
            continue
        sn = snaps.get(loan.id)
        if sn:
            pos = {"principal": q2(sn.principal_outstanding), "interest": q2(sn.interest_accrued + sn.interest_due),
                   "fees": q2(sn.fees_outstanding), "penalties": q2(sn.penalties_outstanding), "overdue": q2(sn.amount_overdue), "dpd": sn.dpd}
        elif d >= today:
            if loan.status not in ("ACTIVE",) and bals[loan.id].principal_outstanding == 0:
                continue
            ctx = await svc.load_ctx(db, loan, None)
            bl = ctx.bal
            pos = {"principal": q2(bl.principal_outstanding), "interest": q2(bl.interest_accrued + bl.interest_due),
                   "fees": q2(bl.fees_outstanding), "penalties": q2(bl.penalties_outstanding),
                   "overdue": svc.amount_overdue(ctx.insts, d + timedelta(days=1)), "dpd": svc.dpd(ctx.insts, d, tolerance=tol)}
        else:
            ctx = await svc.load_ctx(db, loan, None)
            x = await svc.balances_as_of(ctx, d)
            pos = {"principal": Decimal(x["principal_outstanding"]), "interest": Decimal(x["interest_accrued"]) + Decimal(x["interest_due"]),
                   "fees": Decimal(x["fees_outstanding"]), "penalties": Decimal(x["penalties_outstanding"]),
                   "overdue": Decimal(x["amount_overdue"]), "dpd": int(x["dpd"])}
        if pos["principal"] <= 0 and pos["interest"] <= 0 and pos["fees"] <= 0 and pos["penalties"] <= 0:
            continue
        br = lk["branches"].get(loan.branch_id)
        u = lk["users"].get(off)
        app = lk["apps"].get(loan.application_id)
        out.append({"loan": loan, "borrower": b, "product": prod.code if prod else "-", "product_id": prod.id if prod else None,
                    "branch": br.code if br else "-", "officer_id": off, "officer": u.username if u else "-",
                    "purpose": (app.purpose if app else "") or "", **pos})
    return out


def _bucket(dpd: int) -> str:
    return coll.bucket_of(dpd)


# ============================================================================ portfolio (RPT-01..11)
@report("RPT-01", "Portfolio summary", "សង្ខេបផលប័ត្រ", "Portfolio", ("OWNER", "BRMGR"), ("as_of", "branch_id", "product_id", "currency"),
        "Number of loans and principal outstanding by product, branch and status")
async def rpt01(db, p: P):
    g: dict = defaultdict(lambda: {"loans": 0, "principal": ZERO, "interest": ZERO, "overdue": ZERO})
    for x in await positions(db, p):
        k = (x["product"], x["branch"], x["loan"].status)
        g[k]["loans"] += 1
        g[k]["principal"] += x["principal"]
        g[k]["interest"] += x["interest"]
        g[k]["overdue"] += x["overdue"]
    rows = [{"product": k[0], "branch": k[1], "status": k[2], "loans": v["loans"], "principal": s(v["principal"]),
             "interest": s(v["interest"]), "overdue": s(v["overdue"])} for k, v in sorted(g.items())]
    return {"columns": [col("product", "Product"), col("branch", "Branch"), col("status", "Status", "status"), col("loans", "Loans", "int"),
                        col("principal", "Principal outstanding", "money"), col("interest", "Interest outstanding", "money"),
                        col("overdue", "Amount overdue", "money")],
            "rows": rows, "totals": {"loans": sum(r["loans"] for r in rows), **sum_rows(rows, ["principal", "interest", "overdue"])}}


@report("RPT-02", "Loan register", "បញ្ជីកម្ចី", "Portfolio", ("BRMGR", "AUDITOR"), ("as_of", "branch_id", "product_id", "currency", "status"),
        "All loans with key terms, balances and DPD", personal=True)
async def rpt02(db, p: P):
    rows = []
    for x in await positions(db, p):
        l, b = x["loan"], x["borrower"]
        if p.status and l.status != p.status:
            continue
        rows.append({"account_no": l.account_no, "borrower": b.name_en, "customer_code": b.customer_code, "product": x["product"],
                     "branch": x["branch"], "officer": x["officer"], "disbursed": l.disbursement_date.isoformat(), "amount": s(l.principal),
                     "rate": s(l.rate), "term": l.term, "status": l.status, "principal": s(x["principal"]), "interest": s(x["interest"]),
                     "overdue": s(x["overdue"]), "dpd": x["dpd"], "_loan_id": str(l.id)})
    rows.sort(key=lambda r: r["account_no"])
    return {"columns": [col("account_no", "Loan", "link"), col("borrower", "Borrower"), col("customer_code", "Customer"), col("product", "Product"),
                        col("branch", "Branch"), col("officer", "Officer"), col("disbursed", "Disbursed", "date"), col("amount", "Amount", "money"),
                        col("rate", "Rate %"), col("term", "Term", "int"), col("status", "Status", "status"),
                        col("principal", "Principal outstanding", "money"), col("interest", "Interest", "money"),
                        col("overdue", "Overdue", "money"), col("dpd", "DPD", "int")],
            "rows": rows, "totals": {"account_no": f"{len(rows)} loans", **sum_rows(rows, ["amount", "principal", "interest", "overdue"])}}


@report("RPT-03", "Disbursement report", "របាយការណ៍បញ្ចេញប្រាក់", "Portfolio", ("BRMGR", "ACCT"), ("date_from", "date_to", "branch_id", "currency"),
        "Confirmed disbursements by date, product, officer and method; fees deducted and net paid")
async def rpt03(db, p: P):
    lk = await lookups(db)
    stmt = (select(Disbursement, Loan).join(Loan, Loan.id == Disbursement.loan_id)
            .where(Disbursement.status.in_(("CONFIRMED", "REVERSED")), Disbursement.value_date >= p.date_from,
                   Disbursement.value_date <= p.date_to, Disbursement.currency == p.currency).order_by(Disbursement.value_date))
    if p.branch_id:
        stmt = stmt.where(Disbursement.branch_id == p.branch_id)
    rows = []
    for d, l in (await db.execute(stmt)).all():
        prod = product_of(lk, l)
        u = lk["users"].get(officer_of(lk, l))
        rows.append({"reference": d.reference, "value_date": d.value_date.isoformat(), "account_no": l.account_no, "_loan_id": str(l.id),
                     "product": prod.code if prod else "-", "officer": u.username if u else "-", "method": d.method, "status": d.status,
                     "amount": s(d.amount), "fees": s(d.fee_total), "net": s(d.net_amount)})
    live = [r for r in rows if r["status"] == "CONFIRMED"]
    return {"columns": [col("reference", "Reference"), col("value_date", "Date", "date"), col("account_no", "Loan", "link"), col("product", "Product"),
                        col("officer", "Officer"), col("method", "Method", "status"), col("status", "Status", "status"),
                        col("amount", "Gross", "money"), col("fees", "Fees deducted", "money"), col("net", "Net paid", "money")],
            "rows": rows, "totals": {"reference": f"{len(live)} confirmed", **sum_rows(live, ["amount", "fees", "net"])},
            "notes": ["Totals exclude reversed disbursements."]}


@report("RPT-04", "New loans and growth", "កម្ចីថ្មី និងកំណើន", "Portfolio", ("OWNER",), ("date_from", "date_to", "branch_id", "currency"),
        "New loans, average size and growth against the previous period of the same length")
async def rpt04(db, p: P):
    span = (p.date_to - p.date_from).days + 1
    prev_from, prev_to = p.date_from - timedelta(days=span), p.date_from - timedelta(days=1)

    async def period(a, b):
        stmt = select(Disbursement).where(Disbursement.status == "CONFIRMED", Disbursement.value_date >= a, Disbursement.value_date <= b,
                                          Disbursement.currency == p.currency)
        if p.branch_id:
            stmt = stmt.where(Disbursement.branch_id == p.branch_id)
        ds = (await db.execute(stmt)).scalars().all()
        total = q2(sum((d.amount for d in ds), ZERO))
        return len(ds), total, q2(total / len(ds)) if ds else ZERO
    n1, t1, a1 = await period(p.date_from, p.date_to)
    n0, t0, a0 = await period(prev_from, prev_to)
    out0 = q2(sum((x["principal"] for x in await positions(db, p, prev_to)), ZERO))
    out1 = q2(sum((x["principal"] for x in await positions(db, p, min(p.date_to, date.today()))), ZERO))
    rows = [{"measure": "New loans", "current": str(n1), "previous": str(n0), "change_pct": pct(Decimal(n1 - n0), Decimal(n0))},
            {"measure": "Amount disbursed", "current": s(t1), "previous": s(t0), "change_pct": pct(t1 - t0, t0)},
            {"measure": "Average loan size", "current": s(a1), "previous": s(a0), "change_pct": pct(a1 - a0, a0)},
            {"measure": "Principal outstanding at period end", "current": s(out1), "previous": s(out0), "change_pct": pct(out1 - out0, out0)}]
    return {"columns": [col("measure", "Measure"), col("current", f"{p.date_from:%d/%m/%Y}–{p.date_to:%d/%m/%Y}", "number"),
                        col("previous", f"{prev_from:%d/%m/%Y}–{prev_to:%d/%m/%Y}", "number"), col("change_pct", "Change %", "pct")],
            "rows": rows, "totals": {}}


@report("RPT-05", "Portfolio by loan officer", "ផលប័ត្រតាមមន្ត្រីឥណទាន", "Portfolio", ("BRMGR",), ("as_of", "branch_id", "currency"),
        "Clients, loans, principal outstanding and PAR30 per loan officer")
async def rpt05(db, p: P):
    g: dict = defaultdict(lambda: {"clients": set(), "loans": 0, "principal": ZERO, "par30": ZERO})
    for x in await positions(db, p):
        v = g[x["officer"]]
        v["clients"].add(x["borrower"].id)
        v["loans"] += 1
        v["principal"] += x["principal"]
        if x["dpd"] > 30:
            v["par30"] += x["principal"]
    rows = [{"officer": k, "clients": len(v["clients"]), "loans": v["loans"], "principal": s(v["principal"]), "par30_amount": s(v["par30"]),
             "par30_pct": pct(v["par30"], v["principal"])} for k, v in sorted(g.items())]
    tp, tr = sum((Decimal(r["principal"]) for r in rows), ZERO), sum((Decimal(r["par30_amount"]) for r in rows), ZERO)
    return {"columns": [col("officer", "Loan officer"), col("clients", "Clients", "int"), col("loans", "Loans", "int"),
                        col("principal", "Principal outstanding", "money"), col("par30_amount", "Principal DPD > 30", "money"),
                        col("par30_pct", "PAR30 %", "pct")],
            "rows": rows, "totals": {"clients": sum(r["clients"] for r in rows), "loans": sum(r["loans"] for r in rows),
                                     "principal": s(tp), "par30_amount": s(tr), "par30_pct": pct(tr, tp)}}


@report("RPT-06", "Portfolio by sector and purpose", "ផលប័ត្រតាមវិស័យ និងគោលបំណង", "Portfolio", ("OWNER", "CRANALYST"),
        ("as_of", "branch_id", "currency"), "Concentration by economic sector (borrower activity), loan purpose and province")
async def rpt06(db, p: P):
    g: dict = defaultdict(lambda: [0, ZERO])
    pos = await positions(db, p)
    total = sum((x["principal"] for x in pos), ZERO)
    for x in pos:
        b = x["borrower"]
        for dim, val in (("Sector", b.business_activity or b.occupation or "Not recorded"),
                         ("Purpose", (x["purpose"] or "Not recorded")[:60]),
                         ("Province", ((b.address or {}).get("province") or "Not recorded"))):
            g[(dim, val)][0] += 1
            g[(dim, val)][1] += x["principal"]
    rows = [{"dimension": k[0], "value": k[1], "loans": v[0], "principal": s(v[1]), "share_pct": pct(v[1], total)}
            for k, v in sorted(g.items(), key=lambda kv: (kv[0][0], -kv[1][1]))]
    return {"columns": [col("dimension", "Dimension"), col("value", "Value"), col("loans", "Loans", "int"),
                        col("principal", "Principal outstanding", "money"), col("share_pct", "Share %", "pct")],
            "rows": rows, "totals": {}, "notes": ["Each dimension adds up to the total portfolio separately."]}


@report("RPT-07", "Maturity profile", "ទម្រង់កាលកំណត់", "Portfolio", ("OWNER", "ACCT"), ("as_of", "branch_id", "currency"),
        "Principal outstanding by remaining term and maturity month")
async def rpt07(db, p: P):
    bands = [("≤ 3 months", 92), ("3–6 months", 183), ("6–12 months", 366), ("> 12 months", 10 ** 6)]
    g: dict = defaultdict(lambda: [0, ZERO])
    for x in await positions(db, p):
        bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == x["loan"].id))).scalar_one()
        last = (await db.execute(select(func.max(LoanInstallment.due_date)).where(LoanInstallment.loan_id == x["loan"].id,
                                                                                 LoanInstallment.schedule_version == bal.schedule_version))).scalar_one()
        days = (last - p.as_of).days if last else 0
        band = next(b for b, lim in bands if days <= lim)
        g[("Remaining term", band)][0] += 1
        g[("Remaining term", band)][1] += x["principal"]
        if last:
            g[("Maturity month", last.strftime("%Y-%m"))][0] += 1
            g[("Maturity month", last.strftime("%Y-%m"))][1] += x["principal"]
    order = {b: i for i, (b, _) in enumerate(bands)}
    rows = [{"view": k[0], "band": k[1], "loans": v[0], "principal": s(v[1])}
            for k, v in sorted(g.items(), key=lambda kv: (kv[0][0] != "Remaining term", order.get(kv[0][1], 99), kv[0][1]))]
    return {"columns": [col("view", "View"), col("band", "Band"), col("loans", "Loans", "int"), col("principal", "Principal outstanding", "money")],
            "rows": rows, "totals": {}}


@report("RPT-08", "Restructured loans", "កម្ចីរៀបចំឡើងវិញ", "Portfolio", ("OWNER", "CREDAPPR"), ("as_of", "branch_id"),
        "Loans with executed modifications: type, date, count and current DPD")
async def rpt08(db, p: P):
    stmt = select(LoanModification, Loan).join(Loan, Loan.id == LoanModification.loan_id).where(LoanModification.status == "EXECUTED")
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    counts: dict = defaultdict(int)
    data = (await db.execute(stmt.order_by(LoanModification.executed_at))).all()
    for m, l in data:
        counts[l.id] += 1
    tol = await svc.dpd_tolerance(db)
    rows = []
    for m, l in data:
        ctx = await svc.load_ctx(db, l, None)
        rows.append({"number": m.number, "account_no": l.account_no, "_loan_id": str(l.id), "type": m.mod_type, "treatment": m.overdue_treatment,
                     "effective_date": m.effective_date.isoformat(), "modifications": counts[l.id], "dpd_before": m.dpd_before or 0,
                     "dpd_now": svc.dpd(ctx.insts, p.as_of, tolerance=tol) if l.status == "ACTIVE" else 0,
                     "principal": s(ctx.bal.principal_outstanding), "currency": l.currency, "status": l.status})
    return {"columns": [col("number", "Modification"), col("account_no", "Loan", "link"), col("type", "Type", "status"),
                        col("treatment", "Overdue treatment", "status"), col("effective_date", "Effective", "date"),
                        col("modifications", "Count", "int"), col("dpd_before", "DPD before", "int"), col("dpd_now", "DPD now", "int"),
                        col("principal", "Principal outstanding", "money"), col("currency", "Currency"), col("status", "Loan status", "status")],
            "rows": rows, "totals": {"number": f"{len(rows)} modifications"}}


@report("RPT-09", "Closed loans", "កម្ចីបានបិទ", "Portfolio", ("BRMGR",), ("date_from", "date_to", "branch_id"),
        "Closures by type: paid, early settlement, recovered")
async def rpt09(db, p: P):
    a, b = datetime.combine(p.date_from, datetime.min.time()), datetime.combine(p.date_to + timedelta(days=1), datetime.min.time())
    stmt = (select(LoanStatusHistory, Loan).join(Loan, Loan.id == LoanStatusHistory.loan_id)
            .where(LoanStatusHistory.to_status.in_(("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT")),
                   LoanStatusHistory.created_at >= a, LoanStatusHistory.created_at < b).order_by(LoanStatusHistory.created_at))
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    rows = [{"account_no": l.account_no, "_loan_id": str(l.id), "closure_type": h.to_status, "closed_on": h.created_at.date().isoformat(),
             "amount": s(l.principal), "currency": l.currency, "current_status": l.status, "reason": h.reason or ""}
            for h, l in (await db.execute(stmt)).all()]
    by_type: dict = defaultdict(int)
    for r in rows:
        by_type[r["closure_type"]] += 1
    return {"columns": [col("account_no", "Loan", "link"), col("closure_type", "Closure type", "status"), col("closed_on", "Closed", "date"),
                        col("amount", "Loan amount", "money"), col("currency", "Currency"), col("current_status", "Status now", "status"),
                        col("reason", "Reason")],
            "rows": rows, "totals": {"account_no": ", ".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in by_type.items()) or "0"},
            "notes": ["Recovered (written-off then repaid) closures appear once the write-off workflow is delivered (phase 7)."]}


TXN_LABEL = {"DISBURSEMENT": "Disbursement", "FEE_CHARGED": "Fee charged", "FEE_DEDUCTED": "Fee deducted", "INTEREST_ACCRUED": "Interest accrued",
             "INTEREST_DUE": "Interest billed", "REPAYMENT_ALLOCATION": "Payment", "UNAPPLIED_IN": "Credit held", "UNAPPLIED_OUT": "Credit applied",
             "PENALTY_CHARGED": "Penalty charged", "REVERSAL": "Reversal", "PENALTY_REVERSED": "Penalty recalculated", "FEE_REVERSED": "Fee recalculated",
             "PENALTY_WAIVED": "Penalty waived", "FEE_WAIVED": "Fee waived", "REFUND": "Refund", "MODIFICATION": "Schedule change"}


async def statement(db, loan: Loan, date_from: date, date_to: date) -> dict:
    """FR-LOAN-011 / RPT-10: transactions of a period with opening and closing balances (borrower copy)."""
    comps = ["PRINCIPAL", "INTEREST_ACCRUED", "INTEREST_DUE", "FEE", "PENALTY", "UNAPPLIED"]

    async def bal_at(d: date) -> dict:
        rows = (await db.execute(select(LoanTransaction.component, func.sum(LoanTransaction.amount)).where(
            LoanTransaction.loan_id == loan.id, LoanTransaction.value_date <= d).group_by(LoanTransaction.component))).all()
        m = {c: ZERO for c in comps}
        for c, a in rows:
            m[c] = q2(a)
        return m
    opening = await bal_at(date_from - timedelta(days=1))
    txns = (await db.execute(select(LoanTransaction).where(LoanTransaction.loan_id == loan.id, LoanTransaction.value_date >= date_from,
                                                           LoanTransaction.value_date <= date_to, LoanTransaction.txn_type != "INTEREST_ACCRUED")
                             .order_by(LoanTransaction.value_date, LoanTransaction.seq))).scalars().all()
    receipts = {r.id: r.receipt_no for r in (await db.execute(select(Repayment).where(Repayment.loan_id == loan.id))).scalars().all()}
    running = dict(opening)
    total_owed = lambda m: q2(m["PRINCIPAL"] + m["INTEREST_ACCRUED"] + m["INTEREST_DUE"] + m["FEE"] + m["PENALTY"] - m["UNAPPLIED"])
    rows = []
    # Accrual rows are summarised: the statement shows billed interest, not daily accrual.
    for t in txns:
        running[t.component] = q2(running[t.component] + t.amount)
        if t.amount == 0 and t.txn_type != "MODIFICATION":
            continue
        rows.append({"date": t.value_date.isoformat(), "type": TXN_LABEL.get(t.txn_type, t.txn_type.replace("_", " ").title()),
                     "component": t.component, "reference": receipts.get(t.source_id, "") if t.source_type == "REPAYMENT" else (t.note or "")[:40],
                     "installment": t.installment_no or "", "amount": s(t.amount), "principal_balance": s(running["PRINCIPAL"]),
                     "total_balance": s(total_owed(running))})
    closing = await bal_at(date_to)
    return {"opening": {k: s(v) for k, v in opening.items()}, "closing": {k: s(v) for k, v in closing.items()},
            "opening_total": s(total_owed(opening)), "closing_total": s(total_owed(closing)), "rows": rows}


@report("RPT-10", "Loan statement", "របាយការណ៍គណនីកម្ចី", "Portfolio", ("LOANOFF", "CASHIER"), ("loan_id", "date_from", "date_to"),
        "Per-loan transactions and balances for a period (borrower copy)", personal=True)
async def rpt10(db, p: P):
    if not p.loan_id:
        return {"columns": [], "rows": [], "totals": {}, "notes": ["Choose a loan."]}
    loan = (await db.execute(select(Loan).where(Loan.id == p.loan_id))).scalar_one_or_none()
    if not loan or (p.branch_id and loan.branch_id != p.branch_id):
        return {"columns": [], "rows": [], "totals": {}, "notes": ["Loan not found."]}
    st = await statement(db, loan, p.date_from, p.date_to)
    return {"columns": [col("date", "Date", "date"), col("type", "Transaction"), col("component", "Component", "status"),
                        col("reference", "Reference"), col("installment", "Inst."), col("amount", "Amount", "money"),
                        col("principal_balance", "Principal balance", "money"), col("total_balance", "Total owed", "money")],
            "rows": st["rows"], "totals": {"type": "Closing balance", "total_balance": st["closing_total"]},
            "notes": [f"Loan {loan.account_no} ({loan.currency}). Opening balance owed {st['opening_total']}; closing {st['closing_total']}.",
                      "Daily interest accrual is not listed; billed interest is."]}


@report("RPT-11", "Schedule vs actual", "តារាងធៀបការបង់ជាក់ស្តែង", "Portfolio", ("LOANOFF",), ("loan_id", "as_of"),
        "Scheduled against received amounts by installment")
async def rpt11(db, p: P):
    if not p.loan_id:
        return {"columns": [], "rows": [], "totals": {}, "notes": ["Choose a loan."]}
    loan = (await db.execute(select(Loan).where(Loan.id == p.loan_id))).scalar_one_or_none()
    if not loan or (p.branch_id and loan.branch_id != p.branch_id):
        return {"columns": [], "rows": [], "totals": {}, "notes": ["Loan not found."]}
    ctx = await svc.load_ctx(db, loan, None)
    last_paid = dict((await db.execute(select(RepaymentAllocation.installment_no, func.max(Repayment.value_date))
                                       .join(Repayment, Repayment.id == RepaymentAllocation.repayment_id)
                                       .where(Repayment.loan_id == loan.id, RepaymentAllocation.reversed.is_(False))
                                       .group_by(RepaymentAllocation.installment_no))).all())
    rows = []
    for i in ctx.insts:
        sched = q2(i.principal + i.interest + i.fee + i.penalty)
        paid = q2(i.principal_paid + i.interest_paid + i.fee_paid + i.penalty_paid)
        status = "PAID" if paid >= sched and sched > 0 else ("OVERDUE" if i.due_date < p.as_of and paid < sched else ("PARTIAL" if paid > 0 else "DUE" if i.due_date <= p.as_of else "NOT_DUE"))
        lp = last_paid.get(i.no)
        rows.append({"no": i.no, "due_date": i.due_date.isoformat(), "scheduled": s(sched), "paid": s(paid), "difference": s(paid - sched),
                     "last_payment": lp.isoformat() if lp and paid > 0 else "", "days_late": max(((lp or p.as_of) - i.due_date).days, 0) if i.due_date <= p.as_of else 0,
                     "status": status})
    return {"columns": [col("no", "No", "int"), col("due_date", "Due", "date"), col("scheduled", "Scheduled", "money"), col("paid", "Received", "money"),
                        col("difference", "Difference", "money"), col("last_payment", "Last payment", "date"), col("days_late", "Days late", "int"),
                        col("status", "Status", "status")],
            "rows": rows, "totals": sum_rows(rows, ["scheduled", "paid", "difference"]),
            "notes": [f"Loan {loan.account_no}, schedule version {ctx.bal.schedule_version}."]}


# ============================================================================ collections (RPT-12..20)
@report("RPT-12", "Daily collection report", "របាយការណ៍ប្រមូលប្រាក់ប្រចាំថ្ងៃ", "Collections", ("CASHIER", "BRMGR"), ("as_of", "branch_id", "currency"),
        "Receipts of the day by cashier, method and component; reversals")
async def rpt12(db, p: P):
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    stmt = (select(Repayment, Loan).join(Loan, Loan.id == Repayment.loan_id).where(Repayment.value_date == p.as_of, Repayment.method != "UNAPPLIED",
                                                                                  Repayment.currency == p.currency).order_by(Repayment.created_at))
    if p.branch_id:
        stmt = stmt.where(Repayment.branch_id == p.branch_id)
    rows = []
    for r, l in (await db.execute(stmt)).all():
        comp = defaultdict(lambda: ZERO)
        for a in (await db.execute(select(RepaymentAllocation).where(RepaymentAllocation.repayment_id == r.id))).scalars().all():
            if not a.reversed or r.status == "REVERSED":
                comp[a.component] += a.amount
        rows.append({"receipt_no": r.receipt_no, "account_no": l.account_no, "_loan_id": str(l.id), "cashier": names.get(r.created_by, "-"),
                     "method": r.method, "status": r.status, "amount": s(r.amount), "principal": s(comp["PRINCIPAL"]), "interest": s(comp["INTEREST"]),
                     "fees": s(comp["FEE"]), "penalties": s(comp["PENALTY"]), "unapplied": s(comp["UNAPPLIED"])})
    live = [r for r in rows if r["status"] == "COMPLETED"]
    by_method: dict = defaultdict(lambda: ZERO)
    for r in live:
        by_method[r["method"]] += Decimal(r["amount"])
    return {"columns": [col("receipt_no", "Receipt"), col("account_no", "Loan", "link"), col("cashier", "Cashier"), col("method", "Method", "status"),
                        col("status", "Status", "status"), col("amount", "Amount", "money"), col("principal", "Principal", "money"),
                        col("interest", "Interest", "money"), col("fees", "Fees", "money"), col("penalties", "Penalties", "money"),
                        col("unapplied", "Credit held", "money")],
            "rows": rows, "totals": {"receipt_no": f"{len(live)} receipts", **sum_rows(live, ["amount", "principal", "interest", "fees", "penalties", "unapplied"])},
            "notes": [f"By method: " + (", ".join(f"{k.replace('_', ' ').title()} {v:,.2f}" for k, v in by_method.items()) or "none"),
                      "Reversed receipts are listed but excluded from totals."]}


@report("RPT-13", "Due list", "បញ្ជីដល់កំណត់បង់", "Collections", ("LOANOFF", "COLLOFF"), ("date_from", "date_to", "branch_id", "currency"),
        "Installments due in a period with the amount still to pay, by loan officer", personal=True)
async def rpt13(db, p: P):
    lk = await lookups(db)
    stmt = (select(LoanInstallment, Loan, Borrower, LoanBalance).join(Loan, Loan.id == LoanInstallment.loan_id)
            .join(Borrower, Borrower.id == Loan.borrower_id).join(LoanBalance, LoanBalance.loan_id == Loan.id)
            .where(LoanInstallment.schedule_version == LoanBalance.schedule_version, Loan.status == "ACTIVE", Loan.currency == p.currency,
                   LoanInstallment.due_date >= p.date_from, LoanInstallment.due_date <= p.date_to).order_by(LoanInstallment.due_date))
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    rows = []
    for i, l, b, bal in (await db.execute(stmt)).all():
        left = q2(sum((svc.unpaid(i, c) for c in svc.ALLOC), ZERO)) if i.billed else q2(i.principal + i.interest - i.principal_paid - i.interest_paid)
        if left <= 0:
            continue
        u = lk["users"].get(officer_of(lk, l))
        rows.append({"due_date": i.due_date.isoformat(), "officer": u.username if u else "-", "account_no": l.account_no, "_loan_id": str(l.id),
                     "borrower": b.name_en, "phone": b.phone, "installment": i.no, "amount_due": s(left)})
    rows.sort(key=lambda r: (r["officer"], r["due_date"]))
    return {"columns": [col("due_date", "Due", "date"), col("officer", "Officer"), col("account_no", "Loan", "link"), col("borrower", "Borrower"),
                        col("phone", "Phone"), col("installment", "Inst.", "int"), col("amount_due", "Amount due", "money")],
            "rows": rows, "totals": {"due_date": f"{len(rows)} installments", **sum_rows(rows, ["amount_due"])}}


@report("RPT-14", "Overdue list", "បញ្ជីហួសកំណត់", "Collections", ("COLLOFF",), ("as_of", "branch_id", "currency"),
        "Overdue loans with amounts, DPD, contact data and assigned officer", personal=True)
async def rpt14(db, p: P):
    users = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    cases = {c.loan_id: c for c in (await db.execute(select(CollectionCase).where(CollectionCase.status == "OPEN"))).scalars().all()}
    rows = []
    for x in await positions(db, p):
        if x["dpd"] <= 0:
            continue
        l, b = x["loan"], x["borrower"]
        c = cases.get(l.id)
        rows.append({"account_no": l.account_no, "_loan_id": str(l.id), "borrower": b.name_en, "phone": b.phone, "dpd": x["dpd"],
                     "bucket": _bucket(x["dpd"]), "overdue": s(x["overdue"]), "principal": s(x["principal"]),
                     "penalties": s(x["penalties"]), "officer": x["officer"], "collector": users.get(c.assigned_to, "-") if c else "-"})
    rows.sort(key=lambda r: -r["dpd"])
    return {"columns": [col("account_no", "Loan", "link"), col("borrower", "Borrower"), col("phone", "Phone"), col("dpd", "DPD", "int"),
                        col("bucket", "Bucket"), col("overdue", "Overdue", "money"), col("principal", "Principal outstanding", "money"),
                        col("penalties", "Penalties", "money"), col("officer", "Loan officer"), col("collector", "Collector")],
            "rows": rows, "totals": {"account_no": f"{len(rows)} loans", **sum_rows(rows, ["overdue", "principal", "penalties"])}}


@report("RPT-15", "Aging / bucket report", "របាយការណ៍តាមក្រុមថ្ងៃហួសកំណត់", "Collections", ("OWNER", "BRMGR"), ("as_of", "branch_id", "product_id", "currency"),
        "Count and principal outstanding by DPD bucket")
async def rpt15(db, p: P):
    cfg = await coll.config(db)
    pos = await positions(db, p)
    total = sum((x["principal"] for x in pos), ZERO)
    g = {b[0]: [0, ZERO, ZERO] for b in cfg["buckets"]}
    for x in pos:
        k = coll.bucket_of(x["dpd"], cfg["buckets"])
        g[k][0] += 1
        g[k][1] += x["principal"]
        g[k][2] += x["overdue"]
    rows = [{"bucket": k, "loans": v[0], "principal": s(v[1]), "overdue": s(v[2]), "share_pct": pct(v[1], total)} for k, v in g.items()]
    return {"columns": [col("bucket", "DPD bucket"), col("loans", "Loans", "int"), col("principal", "Principal outstanding", "money"),
                        col("overdue", "Amount overdue", "money"), col("share_pct", "Share %", "pct")],
            "rows": rows, "totals": {"loans": sum(r["loans"] for r in rows), **sum_rows(rows, ["principal", "overdue"]), "share_pct": "100.00" if total else "0.00"}}


@report("RPT-16", "Collection performance", "លទ្ធផលប្រមូលប្រាក់", "Collections", ("BRMGR",), ("date_from", "date_to", "branch_id", "currency"),
        "Amounts falling due in the period against amounts collected on them, by officer and branch")
async def rpt16(db, p: P):
    lk = await lookups(db)
    stmt = (select(LoanInstallment, Loan).join(Loan, Loan.id == LoanInstallment.loan_id).join(LoanBalance, LoanBalance.loan_id == Loan.id)
            .where(LoanInstallment.schedule_version == LoanBalance.schedule_version, Loan.currency == p.currency,
                   LoanInstallment.due_date >= p.date_from, LoanInstallment.due_date <= p.date_to))
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    g: dict = defaultdict(lambda: [ZERO, ZERO])
    for i, l in (await db.execute(stmt)).all():
        u = lk["users"].get(officer_of(lk, l))
        br = lk["branches"].get(l.branch_id)
        k = (br.code if br else "-", u.username if u else "-")
        g[k][0] += q2(i.principal + i.interest)
        g[k][1] += q2(i.principal_paid + i.interest_paid)
    rows = [{"branch": k[0], "officer": k[1], "expected": s(v[0]), "collected": s(v[1]), "rate_pct": pct(v[1], v[0])} for k, v in sorted(g.items())]
    te, tc = sum((Decimal(r["expected"]) for r in rows), ZERO), sum((Decimal(r["collected"]) for r in rows), ZERO)
    return {"columns": [col("branch", "Branch"), col("officer", "Officer"), col("expected", "Expected (principal + interest)", "money"),
                        col("collected", "Collected", "money"), col("rate_pct", "Collection rate %", "pct")],
            "rows": rows, "totals": {"expected": s(te), "collected": s(tc), "rate_pct": pct(tc, te)},
            "notes": ["Collected counts payments allocated to the installments due in the period, whenever they were paid."]}


async def par_table(db, p: P) -> dict:
    pos = await positions(db, p)
    items = [(x["principal"], x["dpd"]) for x in pos]
    overall = [coll.par(items, n) for n in p.thresholds]
    rows = [{"dimension": "Portfolio", "value": "All", **{f"par{n}": o["par_pct"] for n, o in zip(p.thresholds, overall)},
             "outstanding": overall[0]["outstanding"] if overall else "0.00"}]
    for dim, key in (("Branch", "branch"), ("Product", "product"), ("Officer", "officer")):
        g: dict = defaultdict(list)
        for x in pos:
            g[x[key]].append((x["principal"], x["dpd"]))
        for v, its in sorted(g.items()):
            rows.append({"dimension": dim, "value": v, **{f"par{n}": coll.par(its, n)["par_pct"] for n in p.thresholds},
                         "outstanding": s(q2(sum((a for a, _ in its), ZERO)))})
    return {"overall": overall, "rows": rows}


@report("RPT-17", "PAR report", "របាយការណ៍ PAR", "Collections", ("OWNER", "BRMGR"), ("as_of", "branch_id", "currency", "thresholds"),
        "PAR1/7/30/60/90 by branch, product and officer, with the month-end trend")
async def rpt17(db, p: P):
    t = await par_table(db, p)
    trend = []
    d = p.as_of.replace(day=1) - timedelta(days=1)
    for _ in range(5):
        snaps = (await db.execute(select(func.count(LoanBalanceSnapshot.id)).where(LoanBalanceSnapshot.business_date == d))).scalar_one()
        if snaps:
            tp = P(as_of=d, date_from=d, date_to=d, currency=p.currency, branch_id=p.branch_id, thresholds=[30])
            items = [(x["principal"], x["dpd"]) for x in await positions(db, tp)]
            trend.append({"date": d.isoformat(), "par30": coll.par(items, 30)["par_pct"]})
        d = d.replace(day=1) - timedelta(days=1)
    cols = [col("dimension", "Dimension"), col("value", "Value")] + [col(f"par{n}", f"PAR{n} %", "pct") for n in p.thresholds] + \
        [col("outstanding", "Principal outstanding", "money")]
    return {"columns": cols, "rows": t["rows"], "totals": {}, "par": t["overall"], "trend": list(reversed(trend)),
            "notes": ["PAR(n) = principal of loans with DPD > n ÷ principal outstanding of active loans. Written-off loans are excluded."]}


@report("RPT-18", "Promise-to-pay tracking", "តាមដានការសន្យាបង់", "Collections", ("COLLOFF", "BRMGR"), ("date_from", "date_to", "branch_id"),
        "Promises made in the period: kept, broken, pending")
async def rpt18(db, p: P):
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    stmt = (select(PromiseToPay, Loan).join(Loan, Loan.id == PromiseToPay.loan_id)
            .where(PromiseToPay.made_on >= p.date_from, PromiseToPay.made_on <= p.date_to).order_by(PromiseToPay.made_on))
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    rows = [{"made_on": x.made_on.isoformat(), "account_no": l.account_no, "_loan_id": str(l.id), "officer": names.get(x.created_by, "-"),
             "amount": s(x.amount), "currency": x.currency, "promised_date": x.promised_date.isoformat(), "paid": s(x.paid_amount), "status": x.status}
            for x, l in (await db.execute(stmt)).all()]
    by: dict = defaultdict(int)
    for r in rows:
        by[r["status"]] += 1
    decided = by["KEPT"] + by["BROKEN"]
    return {"columns": [col("made_on", "Made", "date"), col("account_no", "Loan", "link"), col("officer", "Officer"), col("amount", "Promised", "money"),
                        col("currency", "Currency"), col("promised_date", "Promised date", "date"), col("paid", "Paid", "money"), col("status", "Status", "status")],
            "rows": rows, "totals": {"made_on": f"{len(rows)} promises"},
            "notes": [f"Kept {by['KEPT']}, broken {by['BROKEN']}, pending {by['PENDING']}, cancelled {by['CANCELLED']}; "
                      f"kept rate {pct(Decimal(by['KEPT']), Decimal(decided))} % of decided promises."]}


@report("RPT-19", "Collection activity log", "កំណត់ហេតុសកម្មភាពប្រមូលប្រាក់", "Collections", ("BRMGR", "AUDITOR"), ("date_from", "date_to", "branch_id"),
        "Contacts by officer and outcome; contacts outside allowed hours are flagged")
async def rpt19(db, p: P):
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    a, b = datetime.combine(p.date_from, datetime.min.time(), tzinfo=timezone.utc), datetime.combine(p.date_to + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    stmt = (select(CollectionContact, Loan).join(Loan, Loan.id == CollectionContact.loan_id)
            .where(CollectionContact.contacted_at >= a, CollectionContact.contacted_at < b).order_by(CollectionContact.contacted_at))
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    rows = [{"contacted_at": x.contacted_at.isoformat(), "officer": names.get(x.created_by, "-"), "account_no": l.account_no, "_loan_id": str(l.id),
             "channel": x.channel, "person": x.person_type, "outcome": x.outcome, "outside_hours": "Yes" if x.outside_hours else "",
             "notes": (x.notes or "")[:120]} for x, l in (await db.execute(stmt)).all()]
    flagged = sum(1 for r in rows if r["outside_hours"])
    return {"columns": [col("contacted_at", "Time", "datetime"), col("officer", "Officer"), col("account_no", "Loan", "link"), col("channel", "Channel", "status"),
                        col("person", "Person", "status"), col("outcome", "Outcome", "status"), col("outside_hours", "Outside hours", "flag"),
                        col("notes", "Notes")],
            "rows": rows, "totals": {"contacted_at": f"{len(rows)} contacts", "outside_hours": str(flagged)}}


@report("RPT-20", "Roll-rate (transition) report", "របាយការណ៍ផ្លាស់ប្តូរក្រុម", "Collections", ("OWNER",), ("compare_date", "as_of", "branch_id", "currency"),
        "Movement of principal outstanding between DPD buckets from one date to another")
async def rpt20(db, p: P):
    cfg = await coll.config(db)
    start = p.compare_date or (p.as_of.replace(day=1) - timedelta(days=1))
    a = {x["loan"].id: x for x in await positions(db, p, start)}
    b = {x["loan"].id: x for x in await positions(db, p, p.as_of)}
    labels = [x[0] for x in cfg["buckets"]] + ["Closed / repaid"]
    m: dict = defaultdict(lambda: ZERO)
    for lid, x in a.items():
        frm = coll.bucket_of(x["dpd"], cfg["buckets"])
        to = coll.bucket_of(b[lid]["dpd"], cfg["buckets"]) if lid in b else "Closed / repaid"
        m[(frm, to)] += x["principal"]
    rows = []
    for frm in labels[:-1]:
        tot = sum((m[(frm, t)] for t in labels), ZERO)
        rows.append({"from": frm, **{f"to_{i}": pct(m[(frm, t)], tot) for i, t in enumerate(labels)}, "principal": s(tot)})
    return {"columns": [col("from", f"Bucket on {start:%d/%m/%Y}")] + [col(f"to_{i}", f"{t} %", "pct") for i, t in enumerate(labels)] +
                       [col("principal", "Principal at start", "money")],
            "rows": rows, "totals": {}, "notes": [f"Share of each starting bucket's principal by bucket on {p.as_of:%d/%m/%Y}. New loans are not included."]}


# ============================================================================ accounting (RPT-21..30)
async def gl_balances(db, upto: date, currency: str, branch_id=None, since: Optional[date] = None) -> dict:
    stmt = (select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
            .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
            .where(JournalEntry.status.in_(("POSTED", "REVERSED")), JournalEntry.entry_date <= upto, JournalEntry.currency == currency))
    if since:
        stmt = stmt.where(JournalEntry.entry_date >= since)
    if branch_id:
        stmt = stmt.where(JournalEntry.branch_id == branch_id)
    return {c: (q2(d or 0), q2(cr or 0)) for c, d, cr in (await db.execute(stmt.group_by(JournalLine.account_code))).all()}


async def accounts(db) -> dict:
    return {a.code: a for a in (await db.execute(select(GLAccount))).scalars().all()}


@report("RPT-21", "Trial balance", "តារាងតុល្យភាព", "Accounting", ("ACCT",), ("date_from", "date_to", "currency", "branch_id"),
        "Accounts with opening balance, period movements and closing balance")
async def rpt21(db, p: P):
    accts = await accounts(db)
    opening = await gl_balances(db, p.date_from - timedelta(days=1), p.currency, p.branch_id)
    moves = await gl_balances(db, p.date_to, p.currency, p.branch_id, since=p.date_from)
    rows = []
    for code in sorted(set(opening) | set(moves)):
        od, oc = opening.get(code, (ZERO, ZERO))
        md, mc = moves.get(code, (ZERO, ZERO))
        if not (od or oc or md or mc):
            continue
        a = accts.get(code)
        rows.append({"code": code, "name": a.name_en if a else code, "type": a.account_type if a else "", "opening": s(od - oc), "debit": s(md),
                     "credit": s(mc), "closing": s(od - oc + md - mc)})
    tot = sum_rows(rows, ["opening", "debit", "credit", "closing"])
    return {"columns": [col("code", "Account"), col("name", "Name"), col("type", "Type", "status"), col("opening", "Opening (Dr − Cr)", "money"),
                        col("debit", "Debits", "money"), col("credit", "Credits", "money"), col("closing", "Closing (Dr − Cr)", "money")],
            "rows": rows, "totals": tot, "notes": ["Balances are shown as debit minus credit; totals of a balanced ledger are zero."]}


@report("RPT-22", "General ledger detail", "សៀវភៅធំលម្អិត", "Accounting", ("ACCT", "AUDITOR"), ("date_from", "date_to", "currency", "account_code", "branch_id"),
        "Journal lines by account with links to their source")
async def rpt22(db, p: P):
    stmt = (select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
            .where(JournalEntry.status.in_(("POSTED", "REVERSED")), JournalEntry.entry_date >= p.date_from, JournalEntry.entry_date <= p.date_to,
                   JournalEntry.currency == p.currency).order_by(JournalLine.account_code, JournalEntry.entry_date, JournalEntry.number).limit(5000))
    if p.account_code:
        stmt = stmt.where(JournalLine.account_code == p.account_code)
    if p.branch_id:
        stmt = stmt.where(JournalEntry.branch_id == p.branch_id)
    rows = [{"account": l.account_code, "date": j.entry_date.isoformat(), "journal": j.number, "source": j.source_type, "description": j.description[:90],
             "debit": s(l.debit), "credit": s(l.credit), "_loan_id": str(j.loan_id) if j.loan_id else None} for l, j in (await db.execute(stmt)).all()]
    return {"columns": [col("account", "Account"), col("date", "Date", "date"), col("journal", "Journal"), col("source", "Source", "status"),
                        col("description", "Description"), col("debit", "Debit", "money"), col("credit", "Credit", "money")],
            "rows": rows, "totals": sum_rows(rows, ["debit", "credit"])}


@report("RPT-23", "Journal register", "បញ្ជីទិនានុប្បវត្តិ", "Accounting", ("ACCT", "AUDITOR"), ("date_from", "date_to", "currency"),
        "Journals by source, manual journals and reversals")
async def rpt23(db, p: P):
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    stmt = (select(JournalEntry).where(JournalEntry.entry_date >= p.date_from, JournalEntry.entry_date <= p.date_to,
                                       JournalEntry.currency == p.currency).order_by(JournalEntry.entry_date, JournalEntry.number).limit(5000))
    rows = [{"number": j.number, "date": j.entry_date.isoformat(), "source": j.source_type, "manual": "Yes" if j.manual else "",
             "status": j.status, "reversal": "Yes" if j.reversal_of_id else "", "description": j.description[:90], "total": s(j.total),
             "created_by": names.get(j.created_by, "system"), "approved_by": names.get(j.approved_by, "")} for j in (await db.execute(stmt)).scalars().all()]
    by: dict = defaultdict(int)
    for r in rows:
        by[r["source"]] += 1
    return {"columns": [col("number", "Journal"), col("date", "Date", "date"), col("source", "Source", "status"), col("manual", "Manual", "flag"),
                        col("status", "Status", "status"), col("reversal", "Reversal", "flag"), col("description", "Description"),
                        col("total", "Amount", "money"), col("created_by", "Created by"), col("approved_by", "Approved by")],
            "rows": rows, "totals": {"number": f"{len(rows)} journals"},
            "notes": ["By source: " + ", ".join(f"{k} {v}" for k, v in sorted(by.items()))]}


@report("RPT-24", "Income statement (management)", "របាយការណ៍ចំណូល (គ្រប់គ្រង)", "Accounting", ("OWNER", "ACCT"), ("date_from", "date_to", "currency", "branch_id"),
        "Interest, fee and penalty income; impairment; expenses for the period")
async def rpt24(db, p: P):
    accts = await accounts(db)
    moves = await gl_balances(db, p.date_to, p.currency, p.branch_id, since=p.date_from)
    rows, rev, exp = [], ZERO, ZERO
    for kind, label in (("REVENUE", "Income"), ("EXPENSE", "Expenses")):
        for code in sorted(c for c, a in accts.items() if a.account_type == kind):
            d, c = moves.get(code, (ZERO, ZERO))
            amt = q2(c - d) if kind == "REVENUE" else q2(d - c)
            if not amt:
                continue
            rows.append({"section": label, "code": code, "name": accts[code].name_en, "amount": s(amt)})
            if kind == "REVENUE":
                rev += amt
            else:
                exp += amt
    rows.append({"section": "Result", "code": "", "name": "Total income", "amount": s(rev)})
    rows.append({"section": "Result", "code": "", "name": "Total expenses", "amount": s(exp)})
    return {"columns": [col("section", "Section"), col("code", "Account"), col("name", "Name"), col("amount", "Amount", "money")],
            "rows": rows, "totals": {"name": "Net profit (loss)", "amount": s(rev - exp)},
            "notes": ["Management report from the general ledger; not a statutory financial statement."]}


@report("RPT-25", "Balance sheet (management)", "តារាងតុល្យការ (គ្រប់គ្រង)", "Accounting", ("OWNER", "ACCT"), ("as_of", "currency", "branch_id"),
        "Assets, liabilities and equity from the general ledger")
async def rpt25(db, p: P):
    accts = await accounts(db)
    bals = await gl_balances(db, p.as_of, p.currency, p.branch_id)
    rows, totals = [], defaultdict(lambda: ZERO)
    for kind, label in (("ASSET", "Assets"), ("CONTRA_ASSET", "Assets"), ("LIABILITY", "Liabilities"), ("EQUITY", "Equity")):
        for code in sorted(c for c, a in accts.items() if a.account_type == kind):
            d, c = bals.get(code, (ZERO, ZERO))
            amt = q2(d - c) if kind in ("ASSET", "CONTRA_ASSET") else q2(c - d)
            if not amt:
                continue
            rows.append({"section": label, "code": code, "name": accts[code].name_en, "amount": s(amt)})
            totals[label] += amt
    earnings = ZERO
    for code, a in accts.items():
        d, c = bals.get(code, (ZERO, ZERO))
        if a.account_type == "REVENUE":
            earnings += c - d
        elif a.account_type == "EXPENSE":
            earnings -= d - c
    rows.append({"section": "Equity", "code": "", "name": "Current earnings (not yet closed)", "amount": s(earnings)})
    totals["Equity"] += earnings
    for label in ("Assets", "Liabilities", "Equity"):
        rows.append({"section": "Total", "code": "", "name": f"Total {label.lower()}", "amount": s(totals[label])})
    diff = q2(totals["Assets"] - totals["Liabilities"] - totals["Equity"])
    return {"columns": [col("section", "Section"), col("code", "Account"), col("name", "Name"), col("amount", "Amount", "money")],
            "rows": rows, "totals": {"name": "Assets − liabilities − equity", "amount": s(diff)},
            "notes": ["Memo accounts are excluded. A balanced ledger shows a zero difference."]}


async def _txn_sum(db, p: P, types: tuple, component: Optional[str] = None, sign: int = 1) -> dict:
    lk = await lookups(db)
    stmt = (select(LoanTransaction, Loan).join(Loan, Loan.id == LoanTransaction.loan_id)
            .where(LoanTransaction.txn_type.in_(types), LoanTransaction.value_date >= p.date_from, LoanTransaction.value_date <= p.date_to,
                   Loan.currency == p.currency))
    if component:
        stmt = stmt.where(LoanTransaction.component == component)
    if p.branch_id:
        stmt = stmt.where(Loan.branch_id == p.branch_id)
    out: dict = defaultdict(lambda: ZERO)
    for t, l in (await db.execute(stmt)).all():
        prod = product_of(lk, l)
        out[prod.code if prod else "-"] += sign * t.amount
    return out


@report("RPT-26", "Interest income and accrual", "ចំណូលការប្រាក់ និងការបង្គរ", "Accounting", ("ACCT",), ("date_from", "date_to", "currency", "branch_id"),
        "Interest accrued, billed and collected by product; suspended accrual")
async def rpt26(db, p: P):
    accrued = await _txn_sum(db, p, ("INTEREST_ACCRUED",), "INTEREST_ACCRUED")
    billed = await _txn_sum(db, p, ("INTEREST_DUE",), "INTEREST_DUE")
    collected = await _txn_sum(db, p, ("REPAYMENT_ALLOCATION",), "INTEREST_DUE", -1)
    reversed_ = await _txn_sum(db, p, ("REVERSAL",), "INTEREST_DUE")
    rows = [{"product": k, "accrued": s(accrued[k]), "billed": s(billed[k]), "collected": s(q2(collected[k] - reversed_[k])), "suspended": "0.00"}
            for k in sorted(set(accrued) | set(billed) | set(collected))]
    return {"columns": [col("product", "Product"), col("accrued", "Accrued (net)", "money"), col("billed", "Billed (due)", "money"),
                        col("collected", "Collected", "money"), col("suspended", "Suspended", "money")],
            "rows": rows, "totals": sum_rows(rows, ["accrued", "billed", "collected", "suspended"]),
            "notes": ["Accrual suspension for non-performing loans follows the classification policy (V-09); none is suspended."]}


@report("RPT-27", "Fees and penalties", "កម្រៃ និងប្រាក់ពិន័យ", "Accounting", ("ACCT", "BRMGR"), ("date_from", "date_to", "currency", "branch_id"),
        "Fees and penalties charged, collected, waived and reversed")
async def rpt27(db, p: P):
    rows = []
    for comp, label in (("FEE", "Fees"), ("PENALTY", "Penalties")):
        charged = await _txn_sum(db, p, (f"{comp}_CHARGED",), comp)
        deducted = await _txn_sum(db, p, ("FEE_DEDUCTED",), comp, -1) if comp == "FEE" else {}
        collected = await _txn_sum(db, p, ("REPAYMENT_ALLOCATION",), comp, -1)
        waived = await _txn_sum(db, p, (f"{comp}_WAIVED",), comp, -1)
        recalc = await _txn_sum(db, p, (f"{comp}_REVERSED",), comp, -1)
        for k in sorted(set(charged) | set(collected) | set(waived) | set(recalc)):
            rows.append({"type": label, "product": k, "charged": s(charged.get(k, ZERO)), "collected": s(collected.get(k, ZERO) + deducted.get(k, ZERO)),
                         "waived": s(waived.get(k, ZERO)), "reversed": s(recalc.get(k, ZERO))})
    return {"columns": [col("type", "Type"), col("product", "Product"), col("charged", "Charged", "money"), col("collected", "Collected", "money"),
                        col("waived", "Waived", "money"), col("reversed", "Reversed on recalculation", "money")],
            "rows": rows, "totals": sum_rows(rows, ["charged", "collected", "waived", "reversed"]),
            "notes": ["Collected fees include fees deducted at disbursement."]}


@report("RPT-28", "Subledger reconciliation", "ការផ្ទៀងផ្ទាត់សៀវភៅរង", "Accounting", ("ACCT",), ("as_of",),
        "Loan ledger components against GL control accounts, and balance cache against ledger")
async def rpt28(db, p: P):
    r = await svc.reconcile(db)
    rows = [{"account_code": i["account_code"], "roles": ", ".join(i["roles"]), "currency": i["currency"], "subledger": i["subledger"],
             "general_ledger": i["general_ledger"], "difference": i["difference"]} for i in r["control_accounts"]]
    notes = [f"{'Balanced' if r['balanced'] else 'NOT balanced'} · {r['loans']} loans · cache differences: {len(r['cache_differences'])}"]
    if r["missing_mappings"]:
        notes.append("Missing account mappings: " + ", ".join(r["missing_mappings"]))
    return {"columns": [col("account_code", "Account"), col("roles", "Components"), col("currency", "Currency"), col("subledger", "Loan subledger", "money"),
                        col("general_ledger", "General ledger", "money"), col("difference", "Difference", "money")],
            "rows": rows, "totals": {}, "notes": notes + ["Reconciliation is computed now (current balances)."]}


@report("RPT-29", "Cashier and bank reconciliation", "ការផ្ទៀងផ្ទាត់បេឡា និងធនាគារ", "Accounting", ("ACCT",), ("date_from", "date_to", "branch_id", "currency"),
        "Cashier sessions with variances; bank-channel receipts and pay-outs with their references")
async def rpt29(db, p: P):
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    stmt = select(CashierSession).where(CashierSession.business_date >= p.date_from, CashierSession.business_date <= p.date_to,
                                        CashierSession.currency == p.currency).order_by(CashierSession.business_date)
    if p.branch_id:
        stmt = stmt.where(CashierSession.branch_id == p.branch_id)
    rows = [{"kind": "Cashier session", "date": x.business_date.isoformat(), "reference": x.reference, "who": names.get(x.user_id, "-"),
             "expected": s(x.expected) if x.expected is not None else "", "actual": s(x.counted) if x.counted is not None else "",
             "difference": s(x.variance) if x.variance is not None else "", "status": x.status} for x in (await db.execute(stmt)).scalars().all()]
    rs = select(Repayment).where(Repayment.method.in_(("BANK_TRANSFER", "WALLET")), Repayment.value_date >= p.date_from,
                                 Repayment.value_date <= p.date_to, Repayment.currency == p.currency)
    if p.branch_id:
        rs = rs.where(Repayment.branch_id == p.branch_id)
    for r in (await db.execute(rs)).scalars().all():
        rows.append({"kind": "Bank receipt", "date": r.value_date.isoformat(), "reference": f"{r.receipt_no} / {r.external_reference or '-'}",
                     "who": names.get(r.created_by, "-"), "expected": s(r.amount), "actual": "", "difference": "", "status": r.status})
    ds = select(Disbursement).where(Disbursement.method == "BANK_TRANSFER", Disbursement.value_date >= p.date_from,
                                    Disbursement.value_date <= p.date_to, Disbursement.currency == p.currency)
    for d in (await db.execute(ds)).scalars().all():
        rows.append({"kind": "Bank pay-out", "date": d.value_date.isoformat(), "reference": f"{d.reference} / {d.external_reference or '-'}",
                     "who": names.get(d.executed_by, "-"), "expected": s(d.net_amount), "actual": "", "difference": "", "status": d.status})
    variance = sum((Decimal(r["difference"]) for r in rows if r["difference"]), ZERO)
    return {"columns": [col("kind", "Item"), col("date", "Date", "date"), col("reference", "Reference"), col("who", "User"),
                        col("expected", "Expected / amount", "money"), col("actual", "Counted", "money"), col("difference", "Variance", "money"),
                        col("status", "Status", "status")],
            "rows": rows, "totals": {"difference": s(variance)},
            "notes": ["Bank statement import and automatic matching are not part of this phase: bank items are listed for manual matching."]}


@report("RPT-30", "Write-off and recovery", "ការលុបចោល និងការប្រមូលមកវិញ", "Accounting", ("OWNER", "ACCT"), ("date_from", "date_to", "currency"),
        "Write-offs by date and reason; recoveries")
async def rpt30(db, p: P):
    from app.models.servicing import WriteOff
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    rows = []
    wos = (await db.execute(select(WriteOff, Loan).join(Loan, Loan.id == WriteOff.loan_id).where(
        WriteOff.status == "EXECUTED", WriteOff.currency == p.currency, WriteOff.value_date >= p.date_from,
        WriteOff.value_date <= p.date_to))).all()
    for w, l in wos:
        a = w.amounts or {}
        rows.append({"kind": "Write-off", "account_no": l.account_no, "_loan_id": str(l.id), "reference": w.number, "date": w.value_date.isoformat(),
                     "reason": w.reason, "dpd": w.dpd, "principal": a.get("principal", "0.00"),
                     "interest": s(Decimal(a.get("interest_accrued", "0")) + Decimal(a.get("interest_due", "0"))),
                     "charges": s(Decimal(a.get("fees", "0")) + Decimal(a.get("penalties", "0"))), "written_off": s(w.total or 0),
                     "recovered": "", "approved_by": names.get(w.decided_by, "-")})
    recs = (await db.execute(select(Repayment, Loan).join(Loan, Loan.id == Repayment.loan_id).where(
        Repayment.kind == "RECOVERY", Repayment.status == "COMPLETED", Repayment.currency == p.currency,
        Repayment.value_date >= p.date_from, Repayment.value_date <= p.date_to))).all()
    for r, l in recs:
        rows.append({"kind": "Recovery", "account_no": l.account_no, "_loan_id": str(l.id), "reference": r.receipt_no, "date": r.value_date.isoformat(),
                     "reason": r.note or "", "dpd": "", "principal": "", "interest": "", "charges": "", "written_off": "",
                     "recovered": s(r.amount), "approved_by": names.get(r.created_by, "-")})
    rows.sort(key=lambda r: (r["date"], r["reference"]))
    return {"columns": [col("kind", "Type"), col("account_no", "Loan", "link"), col("reference", "Reference"), col("date", "Date", "date"),
                        col("reason", "Reason"), col("dpd", "DPD"), col("principal", "Principal", "money"), col("interest", "Interest", "money"),
                        col("charges", "Fees and penalties", "money"), col("written_off", "Written off", "money"),
                        col("recovered", "Recovered", "money"), col("approved_by", "Approved / received by")],
            "rows": rows, "totals": sum_rows(rows, ["principal", "interest", "charges", "written_off", "recovered"]),
            "notes": ["Write-offs follow WF-15 (proposal with collection history, Owner approval). Recoveries are cash received on "
                      "written-off loans; they are recorded as recoveries income and reduce the written-off memo."]}


@report("RPT-38", "Loan classification and provision (policy-based)", "ចំណាត់ថ្នាក់ឥណទាន និងសំវិធានធន", "Accounting", ("OWNER", "ACCT"),
        ("as_of", "branch_id", "currency"), "Classification and required allowance per loan under the approved provisioning policy (V-09)",
        personal=True)
async def rpt38(db, p: P):
    from app.core.exceptions import AppException
    from app.services import provisioning as prov
    rows = []
    try:
        pol = await prov.policy_for(db, p.as_of)
    except AppException:
        return {"columns": [col("account_no", "Loan", "link"), col("class", "Class"), col("required", "Required provision", "money")],
                "rows": rows, "totals": {}, "notes": ["No approved provisioning policy is in force on this date. Approve a policy "
                                                       "under Provisioning first (V-09)."]}
    for x in await prov.compute(db, pol, p.as_of, p.branch_id):
        if x["currency"] != p.currency:
            continue
        b = x["borrower"]
        rows.append({"account_no": x["loan"].account_no, "_loan_id": str(x["loan"].id), "borrower": b.name_en, "branch": x["branch"],
                     "product": x["product"], "dpd": x["dpd"], "class": x["class"]["label_en"], "restructured": "Yes" if x["restructured"] else "",
                     "base": s(x["base"]), "rate": x["class"]["rate_pct"], "required": s(x["required"])})
    rows.sort(key=lambda r: (-r["dpd"], r["account_no"]))
    by: dict = defaultdict(lambda: [0, ZERO, ZERO])
    for r in rows:
        by[r["class"]][0] += 1
        by[r["class"]][1] += Decimal(r["base"])
        by[r["class"]][2] += Decimal(r["required"])
    notes = [f"Policy version {pol.version} in force from {pol.effective_from.isoformat()}; base: "
             f"{'principal' if pol.base == 'PRINCIPAL' else 'principal and interest receivable'}."]
    notes += [f"{c['label_en']} ({c['min_dpd']}{'+' if c['max_dpd'] is None else '-' + str(c['max_dpd'])} days, {c['rate_pct']} %): "
              f"{by[c['label_en']][0]} loans, base {s(q2(by[c['label_en']][1]))}, provision {s(q2(by[c['label_en']][2]))}"
              for c in pol.classes]
    notes.append("Management report under the institution's own policy; the regulatory classification format is added only after "
                 "it is confirmed (V-09, V-11).")
    return {"columns": [col("account_no", "Loan", "link"), col("borrower", "Borrower"), col("branch", "Branch"), col("product", "Product"),
                        col("dpd", "DPD"), col("class", "Class"), col("restructured", "Restructured"), col("base", "Provision base", "money"),
                        col("rate", "Rate %"), col("required", "Required provision", "money")],
            "rows": rows, "totals": sum_rows(rows, ["base", "required"]), "notes": notes}


# ============================================================================ control exceptions (RPT-42)
@report("RPT-42", "Control exceptions", "ករណីលើកលែងការត្រួតពិនិត្យ", "Control", ("AUDITOR", "OWNER"), ("date_from", "date_to", "branch_id"),
        "Backdated payments, reversals, waivers, manual journals, reopened loans, after-hours actions, contacts outside hours and exports")
async def rpt42(db, p: P):
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    a = datetime.combine(p.date_from, datetime.min.time(), tzinfo=timezone.utc)
    b = datetime.combine(p.date_to + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    rows = []
    for r, l in (await db.execute(select(Repayment, Loan).join(Loan, Loan.id == Repayment.loan_id).where(
            Repayment.backdate_approval_id.is_not(None), Repayment.created_at >= a, Repayment.created_at < b))).all():
        rows.append({"category": "Backdated payment", "time": r.created_at.isoformat(), "user": names.get(r.created_by, "-"), "reference": r.receipt_no,
                     "detail": f"{l.account_no}: value date {r.value_date:%d/%m/%Y}, {r.amount} {r.currency}"})
    audit = (await db.execute(select(AuditLog).where(AuditLog.created_at >= a, AuditLog.created_at < b).order_by(AuditLog.created_at))).scalars().all()
    cats = {("REVERSE", "Repayment"): "Payment reversal", ("APPROVE_WAIVER", "ChargeWaiver"): "Waiver approved",
            ("EXECUTE", "LoanModification"): "Loan modification", ("APPROVE", "Refund"): "Refund approved"}
    exports = defaultdict(int)
    for e in audit:
        key = (e.action, e.entity_type)
        if key in cats:
            rows.append({"category": cats[key], "time": e.created_at.isoformat(), "user": names.get(e.user_id, "-"), "reference": e.entity_id or "",
                         "detail": (e.reason or "")[:160]})
        if e.action in ("EXPORT", "EXPORT_REPORT"):
            exports[names.get(e.user_id, "-")] += 1
        local_hour = (e.created_at + timedelta(hours=7)).hour
        if e.user_id and e.action not in ("LOGIN", "LOGOUT", "LOGIN_FAILED", "REFRESH") and not (7 <= local_hour < 20):
            rows.append({"category": "After-hours action", "time": e.created_at.isoformat(), "user": names.get(e.user_id, "-"),
                         "reference": e.entity_id or "", "detail": f"{e.action} {e.entity_type}"})
    for j in (await db.execute(select(JournalEntry).where(JournalEntry.manual.is_(True), JournalEntry.created_at >= a, JournalEntry.created_at < b))).scalars().all():
        rows.append({"category": "Manual journal", "time": j.created_at.isoformat(), "user": names.get(j.created_by, "-"), "reference": j.number,
                     "detail": f"{j.description[:100]} · {j.total} {j.currency} · {j.status}"})
    for h, l in (await db.execute(select(LoanStatusHistory, Loan).join(Loan, Loan.id == LoanStatusHistory.loan_id).where(
            LoanStatusHistory.from_status.in_(("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT")), LoanStatusHistory.created_at >= a,
            LoanStatusHistory.created_at < b))).all():
        rows.append({"category": "Reopened loan", "time": h.created_at.isoformat(), "user": names.get(h.created_by, "-"), "reference": l.account_no,
                     "detail": h.reason or ""})
    for x, l in (await db.execute(select(CollectionContact, Loan).join(Loan, Loan.id == CollectionContact.loan_id).where(
            CollectionContact.outside_hours.is_(True), CollectionContact.contacted_at >= a, CollectionContact.contacted_at < b))).all():
        rows.append({"category": "Contact outside hours", "time": x.contacted_at.isoformat(), "user": names.get(x.created_by, "-"),
                     "reference": l.account_no, "detail": f"{x.channel} {x.person_type}: supervisor override"})
    for u, n in exports.items():
        rows.append({"category": "Export volume", "time": "", "user": u, "reference": "", "detail": f"{n} export(s) in the period"})
    rows.sort(key=lambda r: (r["category"], r["time"]))
    by: dict = defaultdict(int)
    for r in rows:
        by[r["category"]] += 1
    return {"columns": [col("category", "Category", "status"), col("time", "Time", "datetime"), col("user", "User"), col("reference", "Reference"),
                        col("detail", "Detail")],
            "rows": rows, "totals": {"category": f"{len(rows)} items"},
            "notes": ["By category: " + (", ".join(f"{k} {v}" for k, v in sorted(by.items())) or "none"),
                      "After-hours means outside 07:00–20:00 Cambodia time. SoD overrides are not possible in this system (maker-checker is enforced)."]}


# ============================================================================ dashboard metrics (FR-DSH-001/005)
async def dashboard_metrics(db, branch_id: Optional[uuid.UUID], currency: str = "USD") -> dict:
    today = date.today()
    p = P(as_of=today, date_from=today.replace(day=1), date_to=today, currency=currency, branch_id=branch_id)
    pos = await positions(db, p)
    active = [x for x in pos if x["loan"].status == "ACTIVE"]
    items = [(x["principal"], x["dpd"]) for x in pos]
    par30 = coll.par(items, 30)
    disb_stmt = select(func.coalesce(func.sum(Disbursement.amount), 0)).where(Disbursement.status == "CONFIRMED", Disbursement.currency == currency)
    rep_stmt = select(func.coalesce(func.sum(Repayment.amount), 0)).where(Repayment.status == "COMPLETED", Repayment.method != "UNAPPLIED",
                                                                         Repayment.currency == currency)
    if branch_id:
        disb_stmt, rep_stmt = disb_stmt.where(Disbursement.branch_id == branch_id), rep_stmt.where(Repayment.branch_id == branch_id)
    cum_disb = q2(Decimal(str((await db.execute(disb_stmt)).scalar_one())))
    cum_rep = q2(Decimal(str((await db.execute(rep_stmt)).scalar_one())))
    per_disb = q2(Decimal(str((await db.execute(disb_stmt.where(Disbursement.value_date >= p.date_from))).scalar_one())))
    per_rep = q2(Decimal(str((await db.execute(rep_stmt.where(Repayment.value_date >= p.date_from))).scalar_one())))
    app_stmt = select(LoanApplication.status, func.count(LoanApplication.id)).group_by(LoanApplication.status)
    if branch_id:
        app_stmt = app_stmt.where(LoanApplication.branch_id == branch_id)
    apps = dict((await db.execute(app_stmt)).all())
    pending_apps = sum(v for k, v in apps.items() if k in ("SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS", "PENDING_CREDIT_ASSESSMENT"))
    awaiting = apps.get("PENDING_APPROVAL", 0)
    up_stmt = (select(func.count(LoanInstallment.id)).join(LoanBalance, LoanBalance.loan_id == LoanInstallment.loan_id).join(Loan, Loan.id == LoanInstallment.loan_id)
               .where(LoanInstallment.schedule_version == LoanBalance.schedule_version, Loan.status == "ACTIVE", Loan.currency == currency,
                      LoanInstallment.due_date >= today, LoanInstallment.due_date <= today + timedelta(days=7)))
    if branch_id:
        up_stmt = up_stmt.where(Loan.branch_id == branch_id)
    upcoming = (await db.execute(up_stmt)).scalar_one()
    perf = await rpt16(db, P(as_of=today, date_from=p.date_from, date_to=today, currency=currency, branch_id=branch_id))
    trend = []
    starts, m = [], today.replace(day=1)
    for _ in range(6):
        starts.append(m)
        m = (m - timedelta(days=1)).replace(day=1)
    for m_start in reversed(starts):
        m_end = min((m_start + timedelta(days=32)).replace(day=1) - timedelta(days=1), today)
        d = q2(Decimal(str((await db.execute(disb_stmt.where(Disbursement.value_date >= m_start, Disbursement.value_date <= m_end))).scalar_one())))
        r = q2(Decimal(str((await db.execute(rep_stmt.where(Repayment.value_date >= m_start, Repayment.value_date <= m_end))).scalar_one())))
        trend.append({"label": m_start.strftime("%b %Y"), "disbursed": float(d), "collected": float(r)})
    return {
        "as_of": datetime.now(timezone.utc).isoformat(), "currency": currency,
        "active_loans": len(active), "principal_outstanding": s(q2(sum((x["principal"] for x in pos), ZERO))),
        "cumulative_disbursed": s(cum_disb), "cumulative_repayments": s(cum_rep), "period_disbursed": s(per_disb), "period_collected": s(per_rep),
        "overdue_balance": s(q2(sum((x["overdue"] for x in pos), ZERO))), "par30": par30, "delinquent_loans": sum(1 for x in pos if x["dpd"] > 0),
        "pending_applications": pending_apps, "awaiting_approval": awaiting, "upcoming_repayments_7d": upcoming,
        "collection_rate_pct": perf["totals"].get("rate_pct", "0.00"),
        "branches": [{"branch": k, "principal": s(q2(sum((x["principal"] for x in pos if x["branch"] == k), ZERO))),
                      "par30_pct": coll.par([(x["principal"], x["dpd"]) for x in pos if x["branch"] == k], 30)["par_pct"]}
                     for k in sorted({x["branch"] for x in pos})],
        "products": [{"product": k, "principal": s(q2(sum((x["principal"] for x in pos if x["product"] == k), ZERO))),
                      "par30_pct": coll.par([(x["principal"], x["dpd"]) for x in pos if x["product"] == k], 30)["par_pct"]}
                     for k in sorted({x["product"] for x in pos})],
        "trend": trend,
        "definitions": {
            "principal_outstanding": "Sum of principal outstanding of loans in the currency (ledger balance cache).",
            "par30": "Principal of loans with DPD > 30 ÷ principal outstanding of active loans (same as RPT-17).",
            "overdue_balance": "Unpaid principal, interest, fees and penalties of installments past their due date.",
            "collection_rate": "Principal and interest collected on installments due this month ÷ amount due (RPT-16).",
        },
    }
