"""Loan classification and provisioning (FR-ACC-008, §12.2 row 15, RPT-38). Phase 8.

The approved policy (versioned, maker-checker, prospective) classifies each loan by days past due into classes with a
provision rate. A run computes the required allowance per loan at a date, compares the total per currency and branch with
the allowance account's balance and posts only the difference:
    increase:  Dr Impairment expense / Cr Allowance for loan losses
    release:   Dr Allowance for loan losses / Cr Impairment expense
Write-offs draw the allowance down (allowance method, WF-15); the next run tops it up again.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, conflict, unprocessable
from app.models.accounting import JournalEntry, JournalLine
from app.models.finance import PROVISION_BASES, ProvisionLine, ProvisionPolicy, ProvisionRun
from app.models.servicing import SYSTEM_MOD_TYPES, LoanModification
from app.services.common import next_document_number
from app.services.posting import cr, dr, post_journal, q2, resolve_account

ZERO = Decimal("0.00")
LIVE = ("POSTED", "REVERSED")


def validate_classes(classes: list[dict], base: str, restructured_min_class: Optional[str]) -> list[dict]:
    """Contiguous DPD ranges from 0 with an open-ended last class; unique codes; rates 0-100."""
    if base not in PROVISION_BASES:
        raise unprocessable("VALIDATION_FAILED", "Unknown provision base", "មូលដ្ឋានសំវិធានធនមិនត្រឹមត្រូវ")
    if not classes or len(classes) > 12:
        raise unprocessable("VALIDATION_FAILED", "Give between 1 and 12 classes", "សូមកំណត់ថ្នាក់ពី ១ ដល់ ១២")
    out, expect, codes = [], 0, set()
    for i, c in enumerate(sorted(classes, key=lambda c: int(c.get("min_dpd") or 0))):
        code = str(c.get("code") or "").strip().upper()
        lo = int(c.get("min_dpd") or 0)
        hi = c.get("max_dpd")
        hi = None if hi in (None, "") else int(hi)
        rate = Decimal(str(c.get("rate_pct") or "0"))
        last = i == len(classes) - 1
        if not code or code in codes:
            raise unprocessable("VALIDATION_FAILED", "Each class needs a unique code", "ថ្នាក់នីមួយៗត្រូវមានកូដមិនស្ទួន")
        if lo != expect:
            raise unprocessable("VALIDATION_FAILED", f"Class {code} must start at {expect} days past due so the ranges have no gaps",
                                f"ថ្នាក់ {code} ត្រូវចាប់ផ្តើមពី {expect} ថ្ងៃ")
        if last and hi is not None:
            raise unprocessable("VALIDATION_FAILED", "The last class must be open-ended (no upper limit)", "ថ្នាក់ចុងក្រោយមិនត្រូវមានដែនកំណត់ខាងលើ")
        if not last and (hi is None or hi < lo):
            raise unprocessable("VALIDATION_FAILED", f"Class {code} needs an upper limit at or above {lo}", f"ថ្នាក់ {code} ត្រូវមានដែនកំណត់ខាងលើ")
        if rate < 0 or rate > 100:
            raise unprocessable("VALIDATION_FAILED", "Rates are between 0 and 100 %", "អត្រាត្រូវនៅចន្លោះ ០ ដល់ ១០០%")
        codes.add(code)
        out.append({"code": code, "label_en": str(c.get("label_en") or code.title())[:60], "label_km": str(c.get("label_km") or "")[:60],
                    "min_dpd": lo, "max_dpd": hi, "rate_pct": str(rate.normalize() if rate == rate.to_integral() else rate)})
        expect = (hi or 0) + 1
    if restructured_min_class and restructured_min_class.upper() not in codes:
        raise unprocessable("VALIDATION_FAILED", "The minimum class for restructured loans is not one of the classes",
                            "ថ្នាក់អប្បបរមាសម្រាប់ឥណទានរៀបចំឡើងវិញមិនត្រឹមត្រូវ")
    return out


def classify(pol: ProvisionPolicy, dpd: int, restructured: bool) -> dict:
    classes = pol.classes
    idx = next((i for i, c in enumerate(classes) if dpd >= c["min_dpd"] and (c["max_dpd"] is None or dpd <= c["max_dpd"])), len(classes) - 1)
    if restructured and pol.restructured_min_class:
        floor = next((i for i, c in enumerate(classes) if c["code"] == pol.restructured_min_class), 0)
        idx = max(idx, floor)
    return classes[idx]


async def policy_for(db: AsyncSession, as_of: date) -> ProvisionPolicy:
    p = (await db.execute(select(ProvisionPolicy).where(ProvisionPolicy.status.in_(("ACTIVE", "SUPERSEDED")),
                                                        ProvisionPolicy.effective_from <= as_of)
                          .order_by(ProvisionPolicy.effective_from.desc(), ProvisionPolicy.version.desc()))).scalars().first()
    if p is None:
        raise conflict("PROVISION_POLICY_MISSING", "No approved provisioning policy is in force on this date (V-09)",
                       "មិនមានគោលការណ៍សំវិធានធនដែលបានអនុម័តសម្រាប់ថ្ងៃនេះ")
    return p


async def compute(db: AsyncSession, pol: ProvisionPolicy, as_of: date, branch_id=None) -> list[dict]:
    """Per-loan classification and required provision (RPT-38). Written-off loans are outside the active portfolio."""
    from app.services import reports as rp

    restructured = set((await db.execute(select(LoanModification.loan_id).where(
        LoanModification.status == "EXECUTED", LoanModification.effective_date <= as_of,
        LoanModification.mod_type.notin_(SYSTEM_MOD_TYPES)))).scalars().all())
    out = []
    for cur in ("USD", "KHR"):
        p = rp.P(as_of=as_of, date_from=as_of, date_to=as_of, currency=cur, branch_id=branch_id)
        for x in await rp.positions(db, p, as_of):
            loan = x["loan"]
            base = x["principal"] + (x["interest"] if pol.base == "PRINCIPAL_AND_INTEREST" else ZERO)
            r = loan.id in restructured
            c = classify(pol, int(x["dpd"]), r)
            rate = Decimal(c["rate_pct"])
            required = q2(base * rate / 100)
            if cur == "KHR":
                required = required.quantize(Decimal("1"))
            out.append({"loan": loan, "borrower": x["borrower"], "branch": x["branch"], "product": x["product"], "currency": cur,
                        "dpd": int(x["dpd"]), "class": c, "restructured": r, "base": q2(base), "rate": rate, "required": required})
    return out


async def allowance_balance(db: AsyncSession, currency: str, branch_id) -> tuple[str, Decimal]:
    code = await resolve_account(db, "LOAN_LOSS_ALLOWANCE", None, branch_id)
    v = (await db.execute(select(func.coalesce(func.sum(JournalLine.credit), 0) - func.coalesce(func.sum(JournalLine.debit), 0))
                          .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                          .where(JournalLine.account_code == code, JournalEntry.currency == currency, JournalEntry.branch_id == branch_id,
                                 JournalEntry.status.in_(LIVE)))).scalar_one()
    return code, q2(v or 0)


async def latest_run(db: AsyncSession) -> Optional[ProvisionRun]:
    return (await db.execute(select(ProvisionRun).where(ProvisionRun.status == "POSTED")
                             .order_by(ProvisionRun.as_of.desc(), ProvisionRun.created_at.desc()))).scalars().first()


async def run(db: AsyncSession, user_id, as_of: date) -> ProvisionRun:
    if as_of > date.today():
        raise unprocessable("VALIDATION_FAILED", "A provision run cannot be dated in the future", "មិនអាចដំណើរការសម្រាប់ថ្ងៃអនាគត")
    last = await latest_run(db)
    if last and as_of < last.as_of:
        raise conflict("PROVISION_RUN_OUT_OF_ORDER", f"A run is already posted for {last.as_of.isoformat()}; runs go forward in date order",
                       "ការគណនាត្រូវដំណើរការតាមលំដាប់ថ្ងៃ")
    if last and as_of == last.as_of:
        raise conflict("PROVISION_RUN_EXISTS", f"Run {last.number} is already posted for this date; reverse it first to run again",
                       "មានការគណនាសម្រាប់ថ្ងៃនេះរួចហើយ")
    pol = await policy_for(db, as_of)
    rows = await compute(db, pol, as_of)
    r = ProvisionRun(number=await next_document_number(db, "PROVISION_RUN", "PRV"), as_of=as_of, policy_id=pol.id, status="POSTED",
                     loans=len(rows), created_by=user_id, totals=[], journal_ids=[], lines=[])
    db.add(r)
    await db.flush()
    groups: dict = defaultdict(lambda: ZERO)
    for x in rows:
        groups[(x["currency"], x["loan"].branch_id)] += x["required"]
        r.lines.append(ProvisionLine(loan_id=x["loan"].id, account_no=x["loan"].account_no, branch_id=x["loan"].branch_id,
                                     currency=x["currency"], dpd=x["dpd"], class_code=x["class"]["code"], restructured=x["restructured"],
                                     base_amount=x["base"], rate_pct=x["rate"], required=x["required"]))
    # branches that had an allowance before but have no loans now are released too
    try:
        code = await resolve_account(db, "LOAN_LOSS_ALLOWANCE")
        for cur, br in (await db.execute(select(JournalEntry.currency, JournalEntry.branch_id)
                                         .join(JournalLine, JournalLine.journal_id == JournalEntry.id)
                                         .where(JournalLine.account_code == code, JournalEntry.status.in_(LIVE),
                                                JournalEntry.branch_id.is_not(None)).distinct())).all():
            groups.setdefault((cur, br), ZERO)
    except AppException:
        pass
    totals, jids = [], []
    for (cur, br), required in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        _, held = await allowance_balance(db, cur, br)
        adj = q2(required - held)
        j = None
        if adj:
            lines = [dr("IMPAIRMENT_EXPENSE", adj), cr("LOAN_LOSS_ALLOWANCE", adj)] if adj > 0 else \
                [dr("LOAN_LOSS_ALLOWANCE", -adj), cr("IMPAIRMENT_EXPENSE", -adj)]
            j = await post_journal(db, user_id=user_id, value_date=as_of, currency=cur, source_type="PROVISION", source_id=r.id,
                                   description=f"Provision {r.number} at {as_of.isoformat()} (policy v{pol.version})",
                                   lines=lines, branch_id=br)
            jids.append(str(j.id))
        totals.append({"currency": cur, "branch_id": str(br) if br else None, "required": str(q2(required)),
                       "previous": str(held), "adjustment": str(adj), "journal": j.number if j else None})
    r.totals, r.journal_ids = totals, jids
    await db.flush()
    return r
