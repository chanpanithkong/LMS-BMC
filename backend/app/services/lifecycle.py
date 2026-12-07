"""CLS (§6.16, WF-12) and RST (§6.14, WF-11): outstanding obligations, closure and reopening, settlement quotes and
early settlement, partial prepayment, and execution of approved loan modifications.

Every schedule change writes a new schedule version; earlier rows stay readable (FR-RST-006, FR-LOAN-008).
Every function works inside the caller's transaction and never commits.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select

from app.core.exceptions import conflict, unprocessable
from app.models.collateral import COLLATERAL_TRANSITIONS, CollateralAsset, CollateralLink, GuaranteeLink
from app.models.ledger import LoanInstallment
from app.models.origination import LOAN_TRANSITIONS, Loan, LoanStatusHistory
from app.models.products import LoanProductVersion
from app.services import charges as chg
from app.services import engine as eng
from app.services import servicing as svc
from app.services.common import assert_transition
from app.services.posting import cr, dr, q2

ZERO = Decimal("0.00")
OWED = ("principal_outstanding", "interest_accrued", "interest_due", "fees_outstanding", "penalties_outstanding")


def _now():
    return datetime.now(timezone.utc)


def outstanding(ctx: svc.Ctx) -> dict:
    b = ctx.bal
    return {f: str(q2(getattr(b, f))) for f in OWED + ("unapplied",)}


def owes_anything(ctx: svc.Ctx) -> bool:
    return any(q2(getattr(ctx.bal, f)) != 0 for f in OWED) or any(
        svc.unpaid(i, c) > 0 for i in ctx.insts for c in svc.ALLOC)


def terms_of(loan: Loan, rate: Optional[Decimal] = None, principal: Optional[Decimal] = None, start: Optional[date] = None,
             term: Optional[int] = None) -> eng.Terms:
    t = loan.terms_snapshot or {}
    rate = Decimal(str(rate if rate is not None else loan.rate))
    annual = rate * 12 if loan.rate_unit == "MONTHLY" else rate
    return eng.Terms(principal=principal if principal is not None else loan.principal, currency=loan.currency, annual_rate=annual,
                     interest_method=loan.interest_method, amortisation=loan.amortisation, day_count=loan.day_count,
                     frequency=loan.frequency, term=term or loan.term, disbursement_date=start or loan.disbursement_date,
                     grace_type=t.get("grace_type") or "NONE", grace_periods=int(t.get("grace_periods") or 0))


async def product_version(db, loan: Loan) -> LoanProductVersion:
    return (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == loan.product_version_id))).scalar_one()


# ----------------------------------------------------------------------------- closure (FR-CLS-005..009)
async def _status(ctx: svc.Ctx, to: str, reason: str) -> None:
    loan = ctx.loan
    assert_transition(LOAN_TRANSITIONS, loan.status, to, "Loan")
    ctx.db.add(LoanStatusHistory(loan_id=loan.id, from_status=loan.status, to_status=to, reason=reason, created_by=ctx.user_id))
    loan.status, loan.status_reason = to, reason


async def close_loan(ctx: svc.Ctx, status: str, reason: str) -> dict:
    """Close a loan that owes nothing: collateral release authorised, guarantees released, collection case closed."""
    if owes_anything(ctx):
        raise conflict("OUTSTANDING_OBLIGATIONS", "The loan cannot be closed while any amount is outstanding",
                       "មិនអាចបិទកម្ចីបានទេ ខណៈនៅមានចំនួនជំពាក់", {"outstanding": outstanding(ctx)})
    await _status(ctx, status, reason)
    if status in ("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT"):
        # Everything was collected: income still held in suspense (e.g. suspended interest later capitalised, phase 9)
        # is recognised now.
        from app.services import recognition as rec
        held = await rec.suspense_balances(ctx)
        lines = await rec.release_lines(ctx, dict(held), dict(held))
        if lines:
            await ctx.journal(date.today(), "SUSPENSE_RELEASE", ctx.loan.id, f"{ctx.loan.account_no}: suspense released on closure", lines)
    released = await release_security(ctx)
    from app.services.collections import close_case
    await close_case(ctx.db, ctx.loan.id, date.today(), "Loan closed")
    from app.api.v1.notifications import notify
    if released["collateral"]:
        await notify(ctx.db, title=f"Collateral release authorised: {ctx.loan.account_no}",
                     message=f"Loan {ctx.loan.account_no} is closed. Return {', '.join(released['collateral'])} to the owner.",
                     severity="INFO", href="/collateral", role_code="CLTOFF", entity_type="Loan", entity_id=str(ctx.loan.id))
    from app.services.comms import queue_event
    await queue_event(ctx.db, ctx.loan, "LOAN_CLOSED", f"closed:{ctx.loan.id}:{date.today().isoformat()}", {}, mandatory=True)
    return released


async def release_security(ctx: svc.Ctx) -> dict:
    """FR-CLS-006: collateral pledged only to this loan becomes Release authorised; guarantees end."""
    out = {"collateral": [], "guarantees": 0}
    links = (await ctx.db.execute(select(CollateralLink).where(CollateralLink.loan_id == ctx.loan.id,
                                                               CollateralLink.status == "PLEDGED"))).scalars().all()
    for l in links:
        a = (await ctx.db.execute(select(CollateralAsset).where(CollateralAsset.id == l.asset_id))).scalar_one()
        others = (await ctx.db.execute(select(CollateralLink).where(CollateralLink.asset_id == a.id, CollateralLink.id != l.id,
                                                                    CollateralLink.status.in_(("PROPOSED", "PLEDGED"))))).scalars().all()
        still_bound = False
        for o in others:
            if o.loan_id:
                ol = (await ctx.db.execute(select(Loan).where(Loan.id == o.loan_id))).scalar_one_or_none()
                still_bound = still_bound or bool(ol and ol.status not in ("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "CANCELLED"))
            else:
                still_bound = True
        l.status = "RELEASED"
        if not still_bound and a.status in ("PLEDGED", "IN_CUSTODY"):
            assert_transition(COLLATERAL_TRANSITIONS, a.status, "RELEASE_AUTHORISED", "Collateral")
            a.status, a.release_authorised_by, a.release_reason = "RELEASE_AUTHORISED", ctx.user_id, f"Loan {ctx.loan.account_no} closed"
            out["collateral"].append(a.code)
    for g in (await ctx.db.execute(select(GuaranteeLink).where(GuaranteeLink.loan_id == ctx.loan.id,
                                                               GuaranteeLink.status.in_(("APPROVED", "ACTIVE"))))).scalars().all():
        g.status, g.released_by = "RELEASED", ctx.user_id
        out["guarantees"] += 1
    return out


async def auto_close(ctx: svc.Ctx) -> Optional[str]:
    """After a payment: a loan with nothing left to pay closes as Closed - paid (or early settlement)."""
    if ctx.loan.status != "ACTIVE" or owes_anything(ctx):
        return None
    status = "CLOSED_EARLY_SETTLEMENT" if ctx.bal.waterfall.get("settled_on") else "CLOSED_PAID"
    await close_loan(ctx, status, "All amounts paid" if status == "CLOSED_PAID" else "Early settlement paid")
    return status


async def reopen_if_owing(ctx: svc.Ctx, reason: str) -> bool:
    """FR-CLS-008: a reversal of the final payment reopens the loan."""
    if ctx.loan.status in ("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT") and owes_anything(ctx):
        await _status(ctx, "ACTIVE", f"Reopened: {reason}")
        return True
    return False


# ----------------------------------------------------------------------------- schedule versions
def current_period(ctx: svc.Ctx, on: date) -> Optional[LoanInstallment]:
    return next((i for i in ctx.insts if not i.billed and i.period_start <= on < i.due_date), None) or \
        next((i for i in ctx.insts if not i.billed), None)


async def new_version(ctx: svc.Ctx, rows: list[dict], effective: date) -> int:
    """Write rows as the next schedule version and switch the loan to it. Old rows are kept."""
    ctx.bal.schedule_version += 1
    v = ctx.bal.schedule_version
    new = []
    for k, r in enumerate(rows, start=1):
        i = LoanInstallment(loan_id=ctx.loan.id, schedule_version=v, no=k, period_start=r["period_start"], due_date=r["due_date"],
                            payment_due_date=r.get("payment_due_date") or r["due_date"], principal=q2(r["principal"]),
                            interest=q2(r["interest"]), fee=q2(r.get("fee", ZERO)), penalty=q2(r.get("penalty", ZERO)),
                            principal_paid=q2(r.get("principal_paid", ZERO)), interest_paid=q2(r.get("interest_paid", ZERO)),
                            fee_paid=q2(r.get("fee_paid", ZERO)), penalty_paid=q2(r.get("penalty_paid", ZERO)),
                            interest_accrued=q2(r.get("interest_accrued", ZERO)), carried_interest=q2(r.get("carried_interest", ZERO)),
                            billed=bool(r.get("billed", False)), created_by=ctx.user_id)
        ctx.db.add(i)
        new.append(i)
    ctx.bal.schedule_from = effective
    await ctx.db.flush()
    ctx.insts = new
    return v


def copy_row(i: LoanInstallment, **over) -> dict:
    r = {"period_start": i.period_start, "due_date": i.due_date, "payment_due_date": i.payment_due_date, "principal": i.principal,
         "interest": i.interest, "fee": i.fee, "penalty": i.penalty, "principal_paid": i.principal_paid,
         "interest_paid": i.interest_paid, "fee_paid": i.fee_paid, "penalty_paid": i.penalty_paid,
         "interest_accrued": i.interest_accrued, "carried_interest": i.carried_interest, "billed": i.billed}
    r.update(over)
    return r


async def bring_to(ctx: svc.Ctx, on: date) -> None:
    """Accrue, bill and charge up to a date before any schedule change."""
    await svc.accrue(ctx, on)
    await svc.bill_due(ctx, on)
    await chg.recalc_penalties(ctx, on, "Before schedule change")


# ----------------------------------------------------------------------------- settlement (FR-CLS-001..004, E13)
def unbilled_principal(ctx: svc.Ctx) -> Decimal:
    return q2(sum((i.principal - i.principal_paid for i in ctx.insts if not i.billed), ZERO))


async def quote(ctx: svc.Ctx, on: date, version: LoanProductVersion, treatment: Optional[str] = None) -> dict:
    """Settlement amount for a date (works on a rolled-back session: callers must not commit after quoting)."""
    er = version.early_repayment or {}
    if not er.get("allowed", True):
        raise conflict("EARLY_REPAYMENT_NOT_ALLOWED", "This product does not allow early settlement", "ផលិតផលនេះមិនអនុញ្ញាតការទូទាត់មុនកាលកំណត់")
    treatment = treatment or er.get("interest_treatment") or "ACCRUED_TO_DATE"
    await svc.bill_due(ctx, on)
    await chg.recalc_penalties(ctx, on, "Settlement quote")
    billed_unpaid = {c: q2(sum((svc.unpaid(i, c) for i in ctx.insts if i.billed), ZERO)) for c in svc.ALLOC}
    p_future = unbilled_principal(ctx)
    cur = current_period(ctx, on)
    t = terms_of(ctx.loan)
    if cur is None or p_future <= 0:
        cur_interest = ZERO
    elif treatment == "FULL_PERIOD":
        cur_interest = q2(cur.interest - cur.carried_interest)
    else:  # ACCRUED_TO_DATE: E13 on the principal still outstanding for the current period
        cur_interest = eng.accrued_interest(p_future, t, cur.period_start, on) if on > cur.period_start else ZERO
    carried = q2(sum((i.carried_interest for i in ctx.insts if not i.billed), ZERO))
    fee_pct = Decimal(str(er.get("fee_pct") or "0"))
    early_fee = q2(p_future * fee_pct / 100) if p_future > 0 else ZERO
    if ctx.loan.currency == "KHR":
        cur_interest, early_fee = cur_interest.quantize(Decimal("1")), early_fee.quantize(Decimal("1"))
    comps = {"principal": str(q2(billed_unpaid["PRINCIPAL"] + p_future)), "interest_due": str(billed_unpaid["INTEREST"]),
             "interest_current_period": str(q2(cur_interest + carried)), "fees": str(billed_unpaid["FEE"]),
             "penalties": str(billed_unpaid["PENALTY"]), "early_settlement_fee": str(early_fee),
             "unapplied_credit": str(q2(-ctx.bal.unapplied))}
    total = q2(sum((Decimal(v) for v in comps.values()), ZERO))
    return {"quote_date": on.isoformat(), "treatment": treatment, "components": comps, "total": str(max(total, ZERO)),
            "currency": ctx.loan.currency, "period_start": cur.period_start.isoformat() if cur else None,
            "day_count": ctx.loan.day_count, "fee_pct": str(fee_pct)}


async def prepare_settlement(ctx: svc.Ctx, on: date, q: dict) -> None:
    """Replace the unbilled rows with one settlement installment due on the settlement date (new schedule version)."""
    comps = q["components"]
    rows = [copy_row(i) for i in ctx.insts if i.billed]
    cur = current_period(ctx, on)
    p_future = unbilled_principal(ctx)
    if p_future > 0 or Decimal(comps["interest_current_period"]) > 0 or Decimal(comps["early_settlement_fee"]) > 0:
        accrued = q2(sum((i.interest_accrued for i in ctx.insts if not i.billed), ZERO))
        carried = q2(sum((i.carried_interest for i in ctx.insts if not i.billed), ZERO))
        rows.append({"period_start": cur.period_start if cur else on, "due_date": on, "principal": p_future,
                     "interest": Decimal(comps["interest_current_period"]), "carried_interest": carried,
                     "interest_accrued": accrued, "billed": False})
    await new_version(ctx, rows, on)
    fee = Decimal(comps["early_settlement_fee"])
    await svc.bill_due(ctx, on)
    if fee > 0:
        await svc.charge(ctx, ctx.insts[-1].no, "FEE", fee, on, "Early settlement fee", "EARLY_SETTLEMENT_FEE")
    ctx.bal.waterfall = {**ctx.bal.waterfall, "settled_on": on.isoformat()}


# ----------------------------------------------------------------------------- partial prepayment (FR-CLS-004, E12)
async def prepare_prepayment(ctx: svc.Ctx, on: date, amount: Decimal, option: str, version: LoanProductVersion) -> dict:
    er = version.early_repayment or {}
    if not er.get("allowed", True):
        raise conflict("EARLY_REPAYMENT_NOT_ALLOWED", "This product does not allow prepayment", "ផលិតផលនេះមិនអនុញ្ញាតការបង់មុន")
    if svc.total_due(ctx, on) > 0:
        raise conflict("AMOUNTS_DUE_FIRST", "Pay the amounts already due before a prepayment", "សូមបង់ចំនួនដល់កំណត់ជាមុនសិន")
    future = [i for i in ctx.insts if not i.billed]
    p_future = unbilled_principal(ctx)
    if not future or amount >= p_future:
        raise unprocessable("VALIDATION_FAILED", "The prepayment must be less than the principal outstanding; use early settlement instead",
                            "ការបង់មុនត្រូវតិចជាងប្រាក់ដើមនៅសល់ សូមប្រើការទូទាត់ផ្តាច់")
    cur = future[0]
    if on < cur.period_start:
        raise unprocessable("VALIDATION_FAILED", "The prepayment date is before the current period", "ថ្ងៃបង់មុនមុនគ្រាបច្ចុប្បន្ន")
    t = terms_of(ctx.loan)
    regular = future[0] if len(future) == 1 else future[1]
    try:
        revised = eng.revise_prepayment(t, balance=p_future, amount=amount, on=on, period_start=cur.period_start,
                                        remaining_due_dates=[i.due_date for i in future], regular_total=q2(regular.principal + regular.interest),
                                        regular_principal=q2(regular.principal), option=option)
    except eng.EngineError as e:
        raise unprocessable(e.code, e.message, "មិនអាចគណនាតារាងថ្មីបាន")
    accrued = q2(sum((i.interest_accrued for i in future), ZERO))
    carried = q2(sum((i.carried_interest for i in future), ZERO))
    rows = [copy_row(i) for i in ctx.insts if i.billed]
    prev = cur.period_start
    for k, r in enumerate(revised):
        rows.append({"period_start": prev, "due_date": r.due_date, "payment_due_date": r.payment_due_date,
                     "principal": r.principal, "interest": q2(r.interest + (carried if k == 0 else ZERO)),
                     "carried_interest": carried if k == 0 else ZERO, "interest_accrued": accrued if k == 0 else ZERO})
        prev = r.due_date
    before = {"installments": len(future), "next_installment": str(q2(cur.principal + cur.interest)), "principal": str(p_future)}
    await new_version(ctx, rows, on)
    fee = q2(amount * Decimal(str(er.get("fee_pct") or "0")) / 100)
    after_first = next(i for i in ctx.insts if not i.billed)
    if fee > 0:
        await svc.charge(ctx, after_first.no, "FEE", fee, on, "Prepayment fee", "PREPAYMENT_FEE")
    return {"before": before, "after": {"installments": len(revised), "next_installment": str(q2(revised[0].principal + revised[0].interest)),
                                         "principal": str(q2(p_future - amount))}, "fee": str(fee), "option": option}


async def advance_to_principal(ctx: svc.Ctx, rep, version: LoanProductVersion) -> Optional[dict]:
    """FR-PAY-005 product rule advance = PREPAY_PRINCIPAL: what a payment leaves after everything due is applied to
    principal with a revised schedule (waterfall.prepay_option REDUCE_TERM or REDUCE_INSTALLMENT) instead of being held.
    A remainder that would pay the loan off stays unapplied (that is an early settlement). The receipt becomes kind
    PREPAYMENT, which, like an explicit prepayment, is corrected by manual adjustment rather than automatic reversal."""
    from app.core.exceptions import AppException
    from app.models.ledger import RepaymentAllocation

    amount = q2(rep.unapplied_amount or 0)
    if amount <= 0 or ctx.bal.waterfall.get("advance") != "PREPAY_PRINCIPAL":
        return None
    if amount >= unbilled_principal(ctx):
        return {"applied": False, "reason": "PAYS_OFF_LOAN"}
    option = ctx.bal.waterfall.get("prepay_option") or "REDUCE_TERM"
    # allocations are append-only once written: relabel the remainder while it is still unsaved (no query before
    # prepare_prepayment's own checks, which are pure; the caller loads the product version up front)
    held = [a for a in rep.allocations if a.component == "UNAPPLIED" and not a.reversed]
    for a in held:
        a.component = "PRINCIPAL"
    try:
        change = await prepare_prepayment(ctx, rep.value_date, amount, option, version)
    except AppException as e:
        for a in held:
            a.component = "UNAPPLIED"
        return {"applied": False, "reason": e.code}
    j = await ctx.journal(rep.value_date, "REPAYMENT", rep.id, f"Advance payment {rep.receipt_no} applied to principal",
                          [dr("UNAPPLIED", amount), cr("LOAN_PRINCIPAL", amount)])
    jid = j.id if j else None
    ctx.txn("UNAPPLIED_OUT", "UNAPPLIED", -amount, rep.value_date, "REPAYMENT", rep.id, journal_id=jid, note="Advance applied to principal")
    ctx.txn("REPAYMENT_ALLOCATION", "PRINCIPAL", -amount, rep.value_date, "REPAYMENT", rep.id, journal_id=jid, note="Prepayment")
    rep.unapplied_amount, rep.kind = ZERO, "PREPAYMENT"
    return {"applied": True, "amount": str(amount), **change}


# ----------------------------------------------------------------------------- modifications (WF-11)
async def modification_rows(ctx: svc.Ctx, mod, effective: date, version: LoanProductVersion, *, extra_principal: Decimal = ZERO,
                            first_due: Optional[date] = None) -> tuple[list[dict], dict]:
    """New schedule rows for a modification, with the overdue treatment applied (FR-RST-007).

    extra_principal: a later tranche added to the principal re-amortised (FR-DISB-008).
    first_due: keep the contractual due dates (index resets and tranches) instead of starting a new period grid.
    CAPITALISE (phase 9, only when the capitalisation module is on): overdue principal is re-amortised and overdue interest
    is added to principal (§11.6 example 10); overdue fees and penalties stay due on the first new row."""
    from app.services import origination as osvc

    billed = [i for i in ctx.insts if i.billed]
    future = [i for i in ctx.insts if not i.billed]
    overdue = [i for i in billed if any(svc.unpaid(i, c) > 0 for c in svc.ALLOC)]
    p_new = unbilled_principal(ctx)
    accrued = q2(sum((i.interest_accrued for i in future), ZERO))
    carried = q2(sum((i.carried_interest for i in future), ZERO))
    p_new = q2(p_new + extra_principal)
    rows: list[dict] = []
    spread_interest, fee_pen, capitalised = ZERO, (ZERO, ZERO), ZERO
    if mod.overdue_treatment == "KEEP_DUE":
        rows += [copy_row(i) for i in overdue]
    elif mod.overdue_treatment == "CAPITALISE":
        capitalised = q2(sum((svc.unpaid(i, "INTEREST") for i in overdue), ZERO))
        p_new = q2(p_new + sum((svc.unpaid(i, "PRINCIPAL") for i in overdue), ZERO) + capitalised)
        fee_pen = (q2(sum((svc.unpaid(i, "FEE") for i in overdue), ZERO)), q2(sum((svc.unpaid(i, "PENALTY") for i in overdue), ZERO)))
    else:  # SPREAD: overdue principal is re-amortised, overdue interest spread, fees and penalties on the first new row
        p_new = q2(p_new + sum((svc.unpaid(i, "PRINCIPAL") for i in overdue), ZERO))
        spread_interest = q2(sum((svc.unpaid(i, "INTEREST") for i in overdue), ZERO))
        fee_pen = (q2(sum((svc.unpaid(i, "FEE") for i in overdue), ZERO)), q2(sum((svc.unpaid(i, "PENALTY") for i in overdue), ZERO)))
    if p_new <= 0:
        raise conflict("NOTHING_TO_RESCHEDULE", "No principal is left to reschedule", "គ្មានប្រាក់ដើមសម្រាប់កែតារាង")
    sched = await osvc.schedule_for(ctx.db, version, amount=p_new, currency=ctx.loan.currency, term=mod.new_installments,
                                    frequency=ctx.loan.frequency, amortisation=ctx.loan.amortisation, rate=mod.new_rate,
                                    grace_type="PRINCIPAL" if mod.grace_periods else "NONE", grace_periods=mod.grace_periods,
                                    disbursement_date=effective, first_due_date=first_due, branch_id=ctx.loan.branch_id)
    n = len(sched["installments"])
    unit = Decimal("1") if ctx.loan.currency == "KHR" else Decimal("0.01")
    each = (spread_interest / n).quantize(unit, rounding="ROUND_DOWN") if n else ZERO
    prev = effective
    for k, r in enumerate(sched["installments"]):
        extra = ZERO
        if spread_interest > 0:
            extra = q2(spread_interest - each * (n - 1)) if k == n - 1 else each
        c = q2(extra + (accrued + carried if k == 0 else ZERO))
        due = date.fromisoformat(r["due_date"])
        rows.append({"period_start": prev, "due_date": due, "payment_due_date": date.fromisoformat(r["payment_due_date"]),
                     "principal": Decimal(r["principal"]), "interest": q2(Decimal(r["interest"]) + c), "carried_interest": c,
                     "fee": fee_pen[0] if k == 0 else ZERO, "penalty": fee_pen[1] if k == 0 else ZERO})
        prev = due
    summary = {"principal_rescheduled": str(p_new), "installments": n, "first_due_date": sched["installments"][0]["due_date"],
               "regular_installment": sched["installments"][min(1, n - 1)]["total"] if n else None,
               "overdue_interest_spread": str(spread_interest), "interest_capitalised": str(capitalised),
               "accrued_interest_carried": str(q2(accrued + carried)),
               "overdue_rows_kept": len(overdue) if mod.overdue_treatment == "KEEP_DUE" else 0,
               "total_interest": str(q2(sum((Decimal(r["interest"]) for r in sched["installments"]), ZERO)))}
    return rows, summary


async def execute_modification(ctx: svc.Ctx, mod, version: LoanProductVersion, *, extra_principal: Decimal = ZERO,
                               first_due: Optional[date] = None) -> int:
    """Execute on the effective date: catch up, record pre-change delinquency, write the new terms and schedule version."""
    eff = mod.effective_date
    await bring_to(ctx, eff)
    mod.dpd_before = svc.dpd(ctx.insts, eff, tolerance=ctx.tolerance)
    await svc.snapshot(ctx, eff)  # delinquency history before the change stays (FR-RST-010)
    # Amounts moved from installments no longer in force: SPREAD moves overdue fees/penalties onto the new first row.
    rows, summary = await modification_rows(ctx, mod, eff, version, extra_principal=extra_principal, first_due=first_due)
    cap = Decimal(summary.get("interest_capitalised") or "0")
    if cap > 0:  # §11.6 example 10: Dr loans receivable / Cr interest receivable; the interest stops being due
        j = await ctx.journal(eff, "CAPITALISATION", mod.id, f"{mod.number}: overdue interest capitalised",
                              [dr("LOAN_PRINCIPAL", cap), cr("INTEREST_RECEIVABLE", cap)])
        ctx.txn("CAPITALISATION", "INTEREST_DUE", -cap, eff, "MODIFICATION", mod.id, journal_id=j.id, note=f"{mod.number}: interest capitalised")
        ctx.txn("CAPITALISATION", "PRINCIPAL", cap, eff, "MODIFICATION", mod.id, journal_id=j.id, note=f"{mod.number}: interest capitalised")
    # Unbilled accrued interest of the dropped rows is carried (carried_interest) on the new first row: it is already
    # in the ledger as accrued and must not be accrued again; move it from accrued to due so billing ignores it.
    future_accrued = q2(sum((i.interest_accrued for i in ctx.insts if not i.billed), ZERO))
    if future_accrued:
        ctx.txn("INTEREST_DUE", "INTEREST_ACCRUED", -future_accrued, eff, "MODIFICATION", mod.id, note=f"{mod.number}: accrued interest carried")
        ctx.txn("INTEREST_DUE", "INTEREST_DUE", future_accrued, eff, "MODIFICATION", mod.id, note=f"{mod.number}: accrued interest carried")
    for r in rows:
        r["interest_accrued"] = ZERO
        if not r.get("billed"):
            r["billed"] = False
    mod.from_version = ctx.bal.schedule_version
    old_terms = {"rate": str(ctx.loan.rate), "term": ctx.loan.term, "terms_version": ctx.loan.terms_version,
                 "schedule_version": ctx.bal.schedule_version}
    v = await new_version(ctx, rows, eff)
    # carried interest is already due: it is billed with the row but never accrued; KEEP_DUE rows keep their billed flag.
    ctx.loan.rate = mod.new_rate
    ctx.loan.terms_version += 1
    ctx.loan.terms_snapshot = {**(ctx.loan.terms_snapshot or {}), "rate": str(mod.new_rate), "modification": mod.number,
                               "terms_version": ctx.loan.terms_version, "remaining_installments": mod.new_installments}
    mod.to_version, mod.old_terms = v, old_terms
    mod.new_terms = {"rate": str(mod.new_rate), "installments": mod.new_installments, "terms_version": ctx.loan.terms_version,
                     "schedule_version": v, **summary}
    ctx.txn("MODIFICATION", "PRINCIPAL", ZERO, eff, "MODIFICATION", mod.id, note=f"{mod.number} {mod.mod_type}: schedule v{v}")
    upto = max(eff, ctx.bal.accrued_to or eff)
    await svc.accrue(ctx, upto)
    await svc.bill_due(ctx, upto)
    from app.services.collections import refresh_case
    await refresh_case(ctx, date.today())
    # The snapshot taken on the effective date keeps the delinquency before the change (DPD, overdue); its balances must
    # follow the ledger, because a same-day capitalisation or tranche changes principal and reports read the snapshot.
    from app.models.ledger import LoanBalanceSnapshot
    snap = (await ctx.db.execute(select(LoanBalanceSnapshot).where(LoanBalanceSnapshot.loan_id == ctx.loan.id,
                                                                   LoanBalanceSnapshot.business_date == eff))).scalar_one_or_none()
    if snap is not None:
        b = ctx.bal
        snap.principal_outstanding, snap.interest_accrued, snap.interest_due = b.principal_outstanding, b.interest_accrued, b.interest_due
        snap.fees_outstanding, snap.penalties_outstanding, snap.unapplied = b.fees_outstanding, b.penalties_outstanding, b.unapplied
    return v



# ----------------------------------------------------------------------------- system schedule versions (phase 9)
async def system_modification(ctx: svc.Ctx, mod_type: str, reason: str, effective: date, new_rate: Decimal, comparison: dict):
    """An executed schedule change that needs no borrower decision (contractual index reset, later tranche): recorded as a
    LoanModification so the schedule-version history shows it; not a restructuring (SYSTEM_MOD_TYPES)."""
    from app.models.servicing import LoanModification
    from app.services.common import next_document_number

    await bring_to(ctx, effective)
    future = [i for i in ctx.insts if not i.billed]
    if not future:
        raise conflict("NO_REMAINING_INSTALLMENTS", "Every installment has fallen due; the schedule cannot be changed this way",
                       "កាលវិភាគគ្មានការបង់រំលស់នៅសល់")
    m = LoanModification(number=await next_document_number(ctx.db, "MODIFICATION", "MOD"), loan_id=ctx.loan.id,
                         branch_id=ctx.loan.branch_id, mod_type=mod_type, reason=reason, effective_date=effective,
                         new_installments=len(future), new_rate=new_rate, grace_periods=0, overdue_treatment="KEEP_DUE",
                         comparison=comparison, status="ACCEPTED", created_by=ctx.user_id, decided_by=ctx.user_id,
                         decided_at=_now())
    ctx.db.add(m)
    await ctx.db.flush()
    return m, future[0].due_date


async def apply_tranche(ctx: svc.Ctx, d, version: LoanProductVersion):
    """FR-DISB-008: a later tranche before the first repayment re-amortises (disbursed so far + tranche) over the remaining
    installments on the contractual due dates; interest already accrued on the earlier tranches is carried."""
    m, first_due = await system_modification(ctx, "TRANCHE", f"Tranche {d.reference} of {d.amount} {d.currency}", d.value_date,
                                             ctx.loan.rate, {"tranche": d.reference, "amount": str(d.amount)})
    v = await execute_modification(ctx, m, version, extra_principal=d.amount, first_due=first_due)
    m.status, m.executed_at, m.executed_by = "EXECUTED", _now(), ctx.user_id
    return m, v
