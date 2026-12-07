"""End of day (§20.4, WF-10 phase 4 steps): accrue interest, bill installments that fall due, apply held unapplied funds,
snapshot balances, expire stale applications, reconcile the subledger to the GL. Idempotent per business date."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_client_ip
from app.core.exceptions import conflict, unprocessable
from app.models.ledger import EodRun
from app.models.origination import Loan
from app.services import charges as chg
from app.services import collections as coll
from app.services import comms
from app.services import lifecycle as lc
from app.services import recognition as rec
from app.services import servicing as svc
from app.services.common import record_audit_log

MAX_CATCH_UP_DAYS = 400


async def last_completed(db: AsyncSession) -> date | None:
    return (await db.execute(select(func.max(EodRun.business_date)).where(EodRun.status == "COMPLETED"))).scalar_one()


async def _run_one(db: AsyncSession, request: Request, user, d: date) -> EodRun:
    run = (await db.execute(select(EodRun).where(EodRun.business_date == d))).scalar_one_or_none()
    if run and run.status == "COMPLETED":
        return run
    if run is None:
        run = EodRun(business_date=d, status="RUNNING", created_by=user.id, summary={})
        db.add(run)
    run.status, run.error = "RUNNING", None
    await db.commit()
    try:
        accrued: dict[str, Decimal] = defaultdict(Decimal)
        penalties: dict[str, Decimal] = defaultdict(Decimal)
        billed = applied = closed = suspension_changes = 0
        executed = await _execute_modifications(db, user, d)  # WF-11: accepted modifications on their effective date
        from app.services import repricing
        repriced = await repricing.apply_due(db, user.id, d)  # FR-CALC-013: approved index values on their effective date
        loans = (await db.execute(select(Loan).where(Loan.status == "ACTIVE").order_by(Loan.account_no))).scalars().all()
        for loan in loans:
            async with svc.loan_lock(loan.id):
                await svc.lock_loan(db, loan.id)
                ctx = await svc.load_ctx(db, loan, user.id)
                if ctx.bal.activated_on and ctx.bal.activated_on > d:
                    continue
                if await rec.update_suspension(ctx, d):  # FR-ACC-006: before the day's accrual
                    suspension_changes += 1
                accrued[loan.currency] += await svc.accrue(ctx, d)
                billed += await svc.bill_due(ctx, d)
                penalties[loan.currency] += await chg.recalc_penalties(ctx, d, "End of day")  # FR-PEN-002
                if await svc.apply_unapplied(ctx, d):
                    applied += 1
                await svc.snapshot(ctx, d)
                if await lc.auto_close(ctx):
                    closed += 1
                else:
                    await coll.refresh_case(ctx, d)  # FR-COLL-003/008
                await db.flush()
        fees_recognised = await rec.amortise_fees(db, user.id, d)  # FR-PEN-009 deferred fees
        promises = await coll.evaluate_promises(db, d)
        follow_ups = await coll.follow_ups_due(db, d)
        messages = {}
        if d == date.today():
            queued = await comms.reminders(db, d)
            messages = {"queued": queued, **(await comms.dispatch(db))}
        await db.commit()
        expired = await _expire(db, request, user)
        recon = await svc.reconcile(db)
        run = (await db.execute(select(EodRun).where(EodRun.business_date == d))).scalar_one()
        run.status, run.loans_processed, run.completed_at = "COMPLETED", len(loans), datetime.now(timezone.utc)
        run.summary = {"accrued": {k: str(v) for k, v in accrued.items()}, "installments_billed": billed,
                       "penalties": {k: str(v) for k, v in penalties.items()}, "loans_closed": closed,
                       "modifications_executed": executed, "rate_resets": repriced, "promises": promises, "follow_ups": follow_ups, "messages": messages,
                       "unapplied_applications": applied, "suspension_changes": suspension_changes,
                       "deferred_fees_recognised": fees_recognised, "applications_expired": expired, "reconciliation": recon}
        await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request), endpoint=str(request.url.path),
                               action="RUN_EOD", entity_type="EodRun", entity_id=str(run.id), old_values=None,
                               new_values={"business_date": d.isoformat(), "loans": len(loans), "balanced": recon["balanced"]})
        await db.commit()
        return run
    except Exception as e:  # posting for the date stays blocked until a successful re-run (§20.4)
        await db.rollback()
        run = (await db.execute(select(EodRun).where(EodRun.business_date == d))).scalar_one()
        run.status, run.error = "FAILED", str(getattr(e, "message", e))[:2000]
        await db.commit()
        raise conflict("EOD_FAILED", f"End of day for {d.isoformat()} failed: {run.error}", "ការបិទថ្ងៃបរាជ័យ")


async def _execute_modifications(db: AsyncSession, user, d: date) -> list[str]:
    from app.models.servicing import LoanModification

    done = []
    mods = (await db.execute(select(LoanModification).where(LoanModification.status == "ACCEPTED",
                                                            LoanModification.effective_date <= d))).scalars().all()
    for m in mods:
        loan = (await db.execute(select(Loan).where(Loan.id == m.loan_id))).scalar_one()
        if loan.status != "ACTIVE":
            continue
        async with svc.loan_lock(loan.id):
            await svc.lock_loan(db, loan.id)
            ctx = await svc.load_ctx(db, loan, user.id)
            await lc.execute_modification(ctx, m, await lc.product_version(db, loan))
            m.status, m.executed_at, m.executed_by = "EXECUTED", datetime.now(timezone.utc), user.id
            await db.flush()
            done.append(m.number)
    return done


async def _expire(db: AsyncSession, request: Request, user) -> list[str]:
    from app.api.v1.applications import run_expiry

    resp = await run_expiry(request, current_user=user, db=db)
    return resp["data"]["expired"]


async def run_eod(db: AsyncSession, request: Request, user, business_date: date) -> list[EodRun]:
    today = date.today()
    if business_date > today:
        raise unprocessable("VALIDATION_FAILED", "End of day cannot run for a future date", "មិនអាចបិទថ្ងៃសម្រាប់ថ្ងៃអនាគត")
    last = await last_completed(db)
    if last and business_date < last:
        done = (await db.execute(select(EodRun).where(EodRun.business_date == business_date))).scalar_one_or_none()
        if done and done.status == "COMPLETED":
            return [done]
        raise conflict("EOD_ALREADY_PAST", f"End of day has already run up to {last.isoformat()}", "ការបិទថ្ងៃបានដំណើរការរួចហើយ")
    start = (last + timedelta(days=1)) if last else business_date
    if (business_date - start).days > MAX_CATCH_UP_DAYS:
        start = business_date - timedelta(days=MAX_CATCH_UP_DAYS)
    runs = []
    d = min(start, business_date)
    while d <= business_date:
        runs.append(await _run_one(db, request, user, d))
        d += timedelta(days=1)
    return runs


def run_out(r: EodRun, names: dict) -> dict:
    return {"id": str(r.id), "business_date": r.business_date.isoformat(), "status": r.status, "loans_processed": r.loans_processed,
            "summary": r.summary, "error": r.error, "run_by": names.get(r.created_by),
            "started_at": r.created_at.isoformat(), "completed_at": r.completed_at.isoformat() if r.completed_at else None}
