"""Variable-rate repricing (phase 9, FR-CALC-013, BR-CALC-006).

A variable-rate product version names an index (rate_index) and a margin. When a new index value is approved, every active
loan on that product family is repriced from the value's effective date: new rate = index + margin, kept within the
product's minimum and maximum rate. The remaining installments get a new schedule version on the same due dates; interest
accrued at the old rate up to the effective date is carried. Loans with an open modification are skipped and reported.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.models.finance import RateIndex, RateIndexValue
from app.models.origination import Loan
from app.models.products import LoanProductVersion
from app.models.servicing import LoanModification
from app.services import lifecycle as lc
from app.services import servicing as svc
from app.services.posting import q2

OPEN_MODS = ("PENDING_APPROVAL", "APPROVED", "ACCEPTED")


def target_rate(version: LoanProductVersion, value_pct: Decimal) -> Decimal:
    r = Decimal(value_pct) + Decimal(version.rate_margin or 0)
    r = max(r, Decimal(version.min_rate))
    if Decimal(version.max_rate) > 0:
        r = min(r, Decimal(version.max_rate))
    return r.quantize(Decimal("0.0001"))


async def loans_on(db: AsyncSession, code: str, currency: Optional[str]) -> list[tuple[Loan, LoanProductVersion]]:
    rows = (await db.execute(select(Loan, LoanProductVersion).join(LoanProductVersion, LoanProductVersion.id == Loan.product_version_id)
                             .where(Loan.status == "ACTIVE", LoanProductVersion.rate_type == "VARIABLE",
                                    LoanProductVersion.rate_index == code).order_by(Loan.account_no))).all()
    return [(l, v) for l, v in rows if currency is None or l.currency == currency]


async def preview(db: AsyncSession, idx: RateIndex, value_pct: Decimal) -> list[dict]:
    out = []
    for loan, v in await loans_on(db, idx.code, idx.currency):
        new = target_rate(v, value_pct)
        out.append({"loan_id": str(loan.id), "account_no": loan.account_no, "currency": loan.currency, "current_rate": str(loan.rate),
                    "new_rate": str(new), "margin": str(v.rate_margin or 0), "changes": q2(new - loan.rate) != 0 or new != loan.rate})
    return out


async def apply_value(db: AsyncSession, user_id, iv: RateIndexValue) -> dict:
    """Reprice every active loan on the index from iv.effective_from. Works in the caller's transaction."""
    idx = (await db.execute(select(RateIndex).where(RateIndex.id == iv.index_id))).scalar_one()
    repriced, unchanged, skipped = [], 0, []
    for loan, v in await loans_on(db, idx.code, idx.currency):
        new = target_rate(v, iv.value_pct)
        if new == Decimal(loan.rate):
            unchanged += 1
            continue
        open_ = (await db.execute(select(LoanModification.number).where(LoanModification.loan_id == loan.id,
                                                                        LoanModification.status.in_(OPEN_MODS)))).scalars().first()
        if open_:
            skipped.append({"account_no": loan.account_no, "reason": f"Open modification {open_}"})
            continue
        async with svc.loan_lock(loan.id):
            await svc.lock_loan(db, loan.id)
            ctx = await svc.load_ctx(db, loan, user_id)
            eff = max(iv.effective_from, ctx.bal.accrued_to or iv.effective_from)
            old = loan.rate
            try:
                async with db.begin_nested():
                    m, first_due = await lc.system_modification(
                        ctx, "RATE_RESET", f"{idx.code} {iv.value_pct}% from {iv.effective_from.isoformat()} + margin {v.rate_margin or 0}",
                        eff, new, {"index": idx.code, "index_value": str(iv.value_pct), "margin": str(v.rate_margin or 0),
                                   "before": {"rate": str(old)}, "after": {"rate": str(new)}})
                    sv = await lc.execute_modification(ctx, m, v, first_due=first_due)
                    m.status, m.executed_at, m.executed_by = "EXECUTED", datetime.now(timezone.utc), user_id
            except AppException as e:
                skipped.append({"account_no": loan.account_no, "reason": e.message})
                continue
            repriced.append({"account_no": loan.account_no, "loan_id": str(loan.id), "from": str(old), "to": str(new),
                             "effective": eff.isoformat(), "modification": m.number, "schedule_version": sv})
    return {"index": idx.code, "value": str(iv.value_pct), "effective_from": iv.effective_from.isoformat(),
            "repriced": repriced, "unchanged": unchanged, "skipped": skipped}


async def apply_due(db: AsyncSession, user_id, d: date) -> list[dict]:
    """End of day: approved values whose effective date has come and that have not been applied yet."""
    out = []
    vals = (await db.execute(select(RateIndexValue).where(RateIndexValue.status == "APPROVED", RateIndexValue.effective_from <= d)
                             .order_by(RateIndexValue.effective_from))).scalars().all()
    for iv in vals:
        s = await apply_value(db, user_id, iv)
        iv.status, iv.applied_at, iv.applied_summary = "APPLIED", datetime.now(timezone.utc), s
        out.append({"index": s["index"], "repriced": len(s["repriced"]), "skipped": len(s["skipped"])})
    return out
