"""AC-07 synthetic portfolio and day-by-day simulation; also the data generator for load tests (Workload W1).

generate(): synthetic legacy rows posted through the real migration code (opening balances, schedules from the engine).
simulate(): for each simulated day and each active loan, the same servicing steps as end of day (accrual, billing,
penalties, unapplied funds, closure) and repayments recorded through the real allocation code — most borrowers pay
on time, some pay part, some miss, some overpay. After the run the loan ledger must reconcile to the general ledger and
to the balance caches with zero differences.
"""
import random
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import Branch, User
from app.models.ledger import Repayment
from app.models.migration import MigrationBatch
from app.models.origination import Loan
from app.services import migration as mig
from app.services.posting import q2

FIRST = ["Sok", "Chan", "Dara", "Sophea", "Vanna", "Rith", "Srey", "Bopha", "Kosal", "Piseth", "Nary", "Sokha"]
LAST = ["Kim", "Chea", "Heng", "Meas", "Ouk", "Pich", "Ros", "Sam", "Touch", "Yim"]


def synthetic_rows(n: int, cutover: date, branches: list[str], rnd: random.Random, tag: str) -> list[dict]:
    rows = []
    for k in range(n):
        principal = Decimal(rnd.choice([300, 500, 800, 1000, 1200, 1500, 2000, 3000, 4000, 5000]))
        term = rnd.choice([6, 9, 12, 18, 24])
        rate = Decimal(rnd.choice([12, 15, 18, 21, 24]))
        paid_periods = rnd.randint(0, max(term - 2, 0))
        remaining = term - paid_periods
        outstanding = q2(principal * remaining / term)
        overdue = rnd.random() < 0.12 and paid_periods > 0
        overdue_p = q2(principal / term) if overdue else Decimal("0")
        interest_due = q2(outstanding * rate / 1200) if overdue else Decimal("0")
        next_due = cutover + timedelta(days=rnd.randint(1, 30))
        rows.append({
            "legacy_loan_no": f"{tag}-{k:06d}", "legacy_customer_code": f"{tag}-C{k:06d}",
            "borrower_name_en": f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", "borrower_name_km": "", "phone": f"0{rnd.randint(10000000, 99999999)}",
            "borrower_type": "INDIVIDUAL", "branch_code": rnd.choice(branches), "legacy_product_code": "PL", "currency": "USD",
            "original_principal": str(principal), "rate": str(rate), "frequency": "MONTHLY",
            "amortisation": rnd.choice(["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL"]), "original_term": str(term),
            "disbursement_date": (cutover - timedelta(days=30 * paid_periods + 5)).isoformat(),
            "principal_outstanding": str(outstanding), "overdue_principal": str(overdue_p), "interest_due": str(interest_due),
            "interest_accrued": "0", "fees_outstanding": "0",
            "penalties_outstanding": str(q2(Decimal(rnd.randint(0, 500)) / 100)) if overdue else "0",
            "unapplied": str(q2(Decimal(rnd.randint(1, 2000)) / 100)) if rnd.random() < 0.05 else "0",
            "oldest_due_date": (cutover - timedelta(days=rnd.randint(1, 60))).isoformat() if overdue else "",
            "current_period_start": (next_due - timedelta(days=30)).isoformat() if next_due - timedelta(days=30) <= cutover else cutover.isoformat(),
            "next_due_date": next_due.isoformat(), "remaining_installments": str(remaining), "legacy_dpd": "",
        })
    return rows


async def generate(db: AsyncSession, n: int, cutover: date, user_id: uuid.UUID, seed: int = 7, tag: Optional[str] = None) -> dict[str, Any]:
    from app.services.common import next_document_number
    rnd = random.Random(seed)
    tag = tag or f"SYN{seed}"
    branches = [b.code for b in (await db.execute(select(Branch).where(Branch.is_active.is_(True)))).scalars().all()]
    rows, summary = await mig.validate(db, synthetic_rows(n, cutover, branches, rnd, tag), [], cutover, {})
    batch = MigrationBatch(number=await next_document_number(db, "MIGRATION", "MIG"), cutover_date=cutover, status="VALIDATED",
                           file_name=f"synthetic-{tag}.generated", product_map={}, rows=rows, summary=summary, created_by=user_id,
                           note="Synthetic portfolio for the AC-07 simulation / load test; not real data")
    db.add(batch)
    await db.flush()
    result = await mig.post_batch(db, batch, user_id)
    batch.status, batch.posted_by, batch.posted_at = "POSTED", user_id, datetime.now(timezone.utc)
    await db.commit()
    return {"batch": batch.number, "batch_id": str(batch.id), **summary, **result,
            "loan_ids": [r["loan_id"] for r in batch.rows if r.get("loan_id")]}


async def simulate(db: AsyncSession, loan_ids: list[str], start: date, days: int, user_id: uuid.UUID, seed: int = 11,
                   progress=None) -> dict[str, Any]:
    """Run `days` business days after `start` (all value dates must be on or before today)."""
    from app.services import charges as chg
    from app.services import lifecycle as lc
    from app.services import servicing as svc
    from app.services.common import next_document_number

    if start + timedelta(days=days) > date.today():
        raise ValueError("the simulated period must end on or before today")
    rnd = random.Random(seed)
    loans = (await db.execute(select(Loan).where(Loan.id.in_([uuid.UUID(i) for i in loan_ids])))).scalars().all()
    ctxs = {l.id: await svc.load_ctx(db, l, user_id) for l in loans}
    # borrower behaviour: 75 % pay on time, 10 % pay part, 8 % pay late, 5 % miss, 2 % overpay
    habit = {lid: rnd.choices(["ON_TIME", "PART", "LATE", "MISS", "OVER"], [75, 10, 8, 5, 2])[0] for lid in ctxs}
    stats = {"days": days, "loans": len(ctxs), "repayments": 0, "amount_received": Decimal("0"), "installments_billed": 0,
             "loans_closed": 0, "penalty_posted": Decimal("0")}
    started = time.monotonic()
    for k in range(1, days + 1):
        d = start + timedelta(days=k)
        for lid, ctx in ctxs.items():
            if ctx.loan.status != "ACTIVE":
                continue
            await svc.accrue(ctx, d)
            stats["installments_billed"] += await svc.bill_due(ctx, d)
            stats["penalty_posted"] += await chg.recalc_penalties(ctx, d, "Simulation day")
            await svc.apply_unapplied(ctx, d)
            # repayments on (or after) the due date according to the borrower's habit
            h = habit[lid]
            pay_day = [i for i in ctx.insts if i.billed and (i.due_date == d or (h == "LATE" and i.due_date + timedelta(days=12) == d))]
            if pay_day and h != "MISS":
                due = svc.total_due(ctx, d)
                if due > 0:
                    amount = {"ON_TIME": due, "LATE": due, "PART": q2(due * Decimal("0.6")), "OVER": q2(due + 25)}[h]
                    rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=ctx.loan.id,
                                    branch_id=ctx.loan.branch_id, amount=amount, currency=ctx.loan.currency, method="BANK_TRANSFER",
                                    value_date=d, external_reference=f"SIM-{uuid.uuid4().hex[:16]}", status="COMPLETED",
                                    created_by=user_id)
                    db.add(rep)
                    await db.flush()
                    await db.refresh(rep, attribute_names=["allocations"])
                    await svc.apply_payment(ctx, rep)
                    stats["repayments"] += 1
                    stats["amount_received"] += amount
            if await lc.auto_close(ctx):
                stats["loans_closed"] += 1
        await db.commit()
        if progress:
            progress(k, d)
    stats["seconds"] = round(time.monotonic() - started, 1)
    rec = await svc.reconcile(db)
    stats.update({"amount_received": str(q2(stats["amount_received"])), "penalty_posted": str(q2(stats["penalty_posted"])),
                  "reconciliation": {"balanced": rec["balanced"], "loans_checked": rec["loans"],
                                     "control_accounts": rec["control_accounts"], "cache_differences": rec["cache_differences"][:50],
                                     "missing_mappings": rec["missing_mappings"]}})
    return stats


async def system_user(db: AsyncSession, username: str = "acct") -> User:
    u = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if not u:
        u = (await db.execute(select(User).where(User.is_active.is_(True)).limit(1))).scalar_one()
    return u
