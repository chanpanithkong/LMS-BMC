"""§20.7 data migration: legacy borrowers and active loans loaded as opening balances (AC-19, RK-10).

Flow: upload (validated dry run, nothing posted) -> post (borrowers, loans, schedules, MIGRATION ledger rows and one opening
journal per loan against MIGRATION_SUSPENSE) -> reconcile by loan, branch and product -> finance sign-off once the suspense
account nets to zero (the accountant clears it with the legacy general-ledger opening journal).

Input: an .xlsx workbook with a "Loans" sheet (one row per loan, borrower columns included) and an optional "Schedule" sheet
(remaining installments), or a .csv file with the Loans columns. Without schedule rows the remaining schedule is generated
by the engine from the outstanding principal, the next due date and the remaining number of installments.
Collateral, guarantors and DPD history are not imported (legacy DPD is kept on the loan for comparison only).
"""
import csv
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import unprocessable
from app.models.accounting import AccountMapping, JournalEntry, JournalLine
from app.models.auth import Branch
from app.models.borrowers import Borrower
from app.models.ledger import LoanBalance, LoanInstallment
from app.models.migration import MigrationBatch
from app.models.origination import Loan, LoanApplication, LoanStatusHistory
from app.models.products import LoanProduct, LoanProductVersion
from app.services.posting import cr, dr, q2

ZERO = Decimal("0")

LOAN_COLUMNS = [
    "legacy_loan_no", "legacy_customer_code", "borrower_name_en", "borrower_name_km", "phone", "borrower_type", "branch_code",
    "legacy_product_code", "currency", "original_principal", "rate", "frequency", "amortisation", "original_term",
    "disbursement_date", "principal_outstanding", "overdue_principal", "interest_due", "interest_accrued", "fees_outstanding",
    "penalties_outstanding", "unapplied", "oldest_due_date", "current_period_start", "next_due_date", "remaining_installments",
    "legacy_dpd",
]
REQUIRED = ["legacy_loan_no", "legacy_customer_code", "borrower_name_en", "phone", "branch_code", "legacy_product_code", "currency",
            "original_principal", "rate", "frequency", "amortisation", "original_term", "disbursement_date", "principal_outstanding"]
MONEY = ["original_principal", "principal_outstanding", "overdue_principal", "interest_due", "interest_accrued", "fees_outstanding",
         "penalties_outstanding", "unapplied"]
DATES = ["disbursement_date", "oldest_due_date", "current_period_start", "next_due_date"]
SCHEDULE_COLUMNS = ["legacy_loan_no", "installment_no", "due_date", "principal", "interest"]
# Phase 7: pledged collateral and guarantors of the migrated loans (optional sheets, one row per item, keyed by legacy_loan_no)
COLLATERAL_COLUMNS = ["legacy_loan_no", "collateral_type", "identifier", "description", "owner_name", "value", "valuation_date",
                      "location"]
GUARANTOR_COLUMNS = ["legacy_loan_no", "name_en", "name_km", "phone", "relationship", "id_type", "id_number", "amount"]
# Components compared in the reconciliation (legacy column -> loan balance field)
RECON = [("principal_outstanding", "principal_outstanding"), ("interest_due", "interest_due"), ("interest_accrued", "interest_accrued"),
         ("fees_outstanding", "fees_outstanding"), ("penalties_outstanding", "penalties_outstanding"), ("unapplied", "unapplied")]


# ----------------------------------------------------------------------------- reading files
def _norm(h: Any) -> str:
    return str(h or "").strip().lower().replace(" ", "_")


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v).strip()


def read_file(name: str, data: bytes) -> tuple[list[dict], list[dict]]:
    """Return (loan rows, schedule rows) as dicts of strings keyed by normalised header."""
    if name.lower().endswith(".csv"):
        text = data.decode("utf-8-sig")
        rows = [{_norm(k): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(text))]
        return rows, []
    if not name.lower().endswith(".xlsx"):
        raise unprocessable("UNSUPPORTED_FILE", "Upload an .xlsx workbook or a .csv file", "សូមផ្ទុកឡើងឯកសារ .xlsx ឬ .csv")
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise unprocessable("UNSUPPORTED_FILE", "The workbook cannot be read", "មិនអាចអានសៀវភៅបញ្ជីបានទេ")

    def sheet(title: str) -> list[dict]:
        ws = next((w for w in wb.worksheets if w.title.strip().lower() == title), None)
        if ws is None:
            return []
        it = ws.iter_rows(values_only=True)
        try:
            head = [_norm(h) for h in next(it)]
        except StopIteration:
            return []
        out = []
        for r in it:
            if r is None or all(c in (None, "") for c in r):
                continue
            out.append({head[i]: _cell(c) for i, c in enumerate(r) if i < len(head) and head[i]})
        return out

    loans = sheet("loans") or (sheet(wb.worksheets[0].title.strip().lower()) if wb.worksheets else [])
    return loans, sheet("schedule")


def read_extras(name: str, data: bytes) -> tuple[list[dict], list[dict]]:
    """Optional "Collateral" and "Guarantors" sheets (xlsx only)."""
    if not name.lower().endswith(".xlsx"):
        return [], []
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        return [], []

    def sheet(title: str) -> list[dict]:
        ws = next((w for w in wb.worksheets if w.title.strip().lower() == title), None)
        if ws is None:
            return []
        it = ws.iter_rows(values_only=True)
        try:
            head = [_norm(h) for h in next(it)]
        except StopIteration:
            return []
        return [{head[i]: _cell(c) for i, c in enumerate(r) if i < len(head) and head[i]}
                for r in it if r is not None and not all(c in (None, "") for c in r)]

    return sheet("collateral"), sheet("guarantors")


def _check_extras(ref: str, cur: str, collateral: list[dict], guarantors: list[dict], errs: list[str]) -> tuple[list[dict], list[dict]]:
    from app.models.collateral import COLLATERAL_TYPES
    cs, gs = [], []
    for k, c in enumerate(collateral, start=1):
        c = {f: (c.get(f) or "").strip() for f in COLLATERAL_COLUMNS}
        t = c["collateral_type"].upper()
        if t not in COLLATERAL_TYPES:
            errs.append(f"collateral {k}: collateral_type must be one of {', '.join(COLLATERAL_TYPES)}")
        for f in ("identifier", "description", "owner_name"):
            if not c[f]:
                errs.append(f"collateral {k}: {f} is required")
        try:
            value = _money(c["value"], cur) if c["value"] else None
            if value is not None and value <= 0:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            errs.append(f"collateral {k}: value is not a valid amount")
            value = None
        vd = None
        if c["valuation_date"]:
            try:
                vd = date.fromisoformat(c["valuation_date"][:10]).isoformat()
            except ValueError:
                errs.append(f"collateral {k}: valuation_date is not a date (YYYY-MM-DD)")
        cs.append({**c, "collateral_type": t, "value": str(value) if value is not None else None, "valuation_date": vd})
    for k, g in enumerate(guarantors, start=1):
        g = {f: (g.get(f) or "").strip() for f in GUARANTOR_COLUMNS}
        for f in ("name_en", "phone", "relationship"):
            if not g[f]:
                errs.append(f"guarantor {k}: {f} is required")
        try:
            amount = _money(g["amount"], cur) if g["amount"] else None
        except (InvalidOperation, ValueError):
            errs.append(f"guarantor {k}: amount is not a valid amount")
            amount = None
        gs.append({**g, "amount": str(amount) if amount is not None else None})
    return cs, gs


def template_workbook() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Loans"
    ws.append(LOAN_COLUMNS)
    ws.append(["LG-0001", "LC-001", "Sok Dara", "សុខ ដារ៉ា", "012345678", "INDIVIDUAL", "HQ", "MICRO", "USD", "1200.00", "18",
               "MONTHLY", "EQUAL_INSTALLMENT", "12", "2026-01-15", "800.00", "92.00", "18.00", "4.50", "0.00", "3.20", "0.00",
               "2026-10-15", "2026-11-15", "2026-12-15", "4", "20"])
    sc = wb.create_sheet("Schedule")
    sc.append(SCHEDULE_COLUMNS)
    co = wb.create_sheet("Collateral")
    co.append(COLLATERAL_COLUMNS)
    co.append(["LG-0001", "MOTORCYCLE", "1A-2345", "Honda Dream 2022, red", "Sok Dara", "900.00", "2026-01-10", "Borrower's home"])
    gu = wb.create_sheet("Guarantors")
    gu.append(GUARANTOR_COLUMNS)
    gu.append(["LG-0001", "Chan Sophea", "ចាន់ សុភា", "098765432", "Sibling", "NATIONAL_ID", "", ""])
    help_ = wb.create_sheet("Read me")
    for line in [
        "One row per active loan on the Loans sheet. Money: 2 decimals (KHR: whole riel). Dates: YYYY-MM-DD.",
        "principal_outstanding includes overdue_principal. interest_due, fees and penalties are billed and unpaid.",
        "interest_accrued: interest earned since current_period_start and not yet billed.",
        "oldest_due_date: due date of the oldest unpaid installment (needed when anything is overdue).",
        "next_due_date and remaining_installments: the future schedule; or list each future installment on the Schedule sheet.",
        "legacy_product_code is mapped to a configured product (same code by default, or the mapping entered on upload).",
        "Loans whose terms the product cannot represent are flagged REVIEW and are not loaded.",
        "Collateral and Guarantors sheets (optional): one row per pledged item or guarantor, linked by legacy_loan_no.",
        "Guarantor amount empty = full guarantee. Collateral value is recorded as a valuation on valuation_date.",
    ]:
        help_.append([line])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ----------------------------------------------------------------------------- validation (dry run)
def _money(v: str, cur: str) -> Decimal:
    d = Decimal(v.replace(",", "")) if v else ZERO
    if d != d.quantize(Decimal("1") if cur == "KHR" else Decimal("0.01")):
        raise InvalidOperation("precision")
    return d


async def validate(db: AsyncSession, loans: list[dict], schedule: list[dict], cutover: date, product_map: dict,
                   collateral: Optional[list[dict]] = None, guarantors: Optional[list[dict]] = None) -> tuple[list[dict], dict]:
    from app.api.v1.products import current_version
    from app.services import origination as osvc

    branches = {b.code.upper(): b for b in (await db.execute(select(Branch))).scalars().all()}
    products = {p.code.upper(): p for p in (await db.execute(select(LoanProduct).options(selectinload(LoanProduct.versions)))).scalars().all()}
    existing = {r for (r,) in (await db.execute(select(Loan.legacy_ref).where(Loan.legacy_ref.is_not(None)))).all()}
    sched_by: dict[str, list[dict]] = defaultdict(list)
    for s in schedule:
        sched_by[s.get("legacy_loan_no", "")].append(s)
    coll_by: dict[str, list[dict]] = defaultdict(list)
    for c in collateral or []:
        coll_by[(c.get("legacy_loan_no") or "").strip()].append(c)
    guar_by: dict[str, list[dict]] = defaultdict(list)
    for g in guarantors or []:
        guar_by[(g.get("legacy_loan_no") or "").strip()].append(g)
    known = {(raw.get("legacy_loan_no") or "").strip() for raw in loans}
    orphans = sorted((set(coll_by) | set(guar_by)) - known)
    seen: set[str] = set()
    out = []
    for n, raw in enumerate(loans, start=2):
        errs: list[str] = []
        review: list[str] = []
        r = {k: (raw.get(k) or "").strip() for k in LOAN_COLUMNS}
        for k in REQUIRED:
            if not r[k]:
                errs.append(f"{k} is required")
        ref = r["legacy_loan_no"]
        if ref in seen:
            errs.append("legacy_loan_no appears twice in the file")
        if ref and ref in existing:
            errs.append("legacy_loan_no was already migrated")
        seen.add(ref)
        cur = r["currency"].upper()
        if cur and cur not in ("USD", "KHR"):
            errs.append("currency must be USD or KHR")
        m: dict[str, Decimal] = {}
        for k in MONEY:
            try:
                m[k] = _money(r[k], cur)
                if m[k] < 0:
                    errs.append(f"{k} cannot be negative")
            except (InvalidOperation, ValueError):
                errs.append(f"{k} is not a valid amount")
        d: dict[str, Optional[date]] = {}
        for k in DATES:
            try:
                d[k] = date.fromisoformat(r[k][:10]) if r[k] else None
            except ValueError:
                errs.append(f"{k} is not a date (YYYY-MM-DD)")
                d[k] = None
        ints: dict[str, int] = {}
        for k in ("original_term", "remaining_installments", "legacy_dpd"):
            try:
                ints[k] = int(Decimal(r[k])) if r[k] else 0
            except (InvalidOperation, ValueError):
                errs.append(f"{k} is not a whole number")
                ints[k] = 0
        try:
            rate = Decimal(r["rate"]) if r["rate"] else ZERO
        except InvalidOperation:
            errs.append("rate is not a number")
            rate = ZERO
        branch = branches.get(r["branch_code"].upper())
        if r["branch_code"] and not branch:
            errs.append(f"branch {r['branch_code']} does not exist")
        pcode = (product_map.get(r["legacy_product_code"]) or r["legacy_product_code"]).upper()
        product = products.get(pcode)
        version = current_version(product, cutover) if product else None
        if r["legacy_product_code"] and not version:
            errs.append(f"legacy product {r['legacy_product_code']} is not mapped to a product in force on the cut-over date")
        P, over = m.get("principal_outstanding", ZERO), m.get("overdue_principal", ZERO)
        if not errs:
            if P > m["original_principal"]:
                errs.append("principal_outstanding is more than original_principal")
            if over > P:
                errs.append("overdue_principal is more than principal_outstanding")
            if (over or m["interest_due"]) and not d["oldest_due_date"]:
                errs.append("oldest_due_date is required when principal or interest is overdue")
            if d["oldest_due_date"] and d["oldest_due_date"] > cutover:
                errs.append("oldest_due_date is after the cut-over date")
            if d["disbursement_date"] and d["disbursement_date"] > cutover:
                errs.append("disbursement_date is after the cut-over date")
            if P == 0 and not any(m[k] for k in MONEY[2:]):
                errs.append("the loan has no outstanding balance (closed loans are not migrated)")
        future_p = P - over
        rows_in = sorted(sched_by.get(ref, []), key=lambda s: int(Decimal(s.get("installment_no") or "0")))
        future: list[dict] = []
        if not errs and future_p > 0:
            if rows_in:
                try:
                    future = [{"due_date": date.fromisoformat(s["due_date"][:10]), "principal": _money(s.get("principal", ""), cur),
                               "interest": _money(s.get("interest", ""), cur)} for s in rows_in]
                except (InvalidOperation, ValueError, KeyError):
                    errs.append("schedule rows have an invalid date or amount")
                if future and sum((f["principal"] for f in future), ZERO) != future_p:
                    errs.append("schedule principal does not add up to principal_outstanding minus overdue_principal")
                if future and future[0]["due_date"] <= cutover:
                    errs.append("schedule rows must be due after the cut-over date")
            elif not d["next_due_date"] or ints["remaining_installments"] < 1:
                errs.append("next_due_date and remaining_installments are required (or give the Schedule rows)")
            elif d["next_due_date"] <= cutover:
                errs.append("next_due_date must be after the cut-over date")
        elif not errs and m["interest_accrued"]:
            errs.append("interest_accrued must be zero when no principal is still to fall due")
        # Terms the product cannot represent -> manual review (§20.7)
        if not errs and version:
            freq, amort = r["frequency"].upper(), r["amortisation"].upper()
            if freq not in (version.frequencies or []):
                review.append(f"frequency {freq} is not offered by product {product.code}")
            if amort not in (version.amortisations or []):
                review.append(f"amortisation {amort} is not offered by product {product.code}")
            if not (Decimal(version.min_rate) <= rate <= Decimal(version.max_rate)):
                review.append(f"rate {rate} is outside the product range {version.min_rate}–{version.max_rate}")
            if not (version.limits or {}).get(cur):
                review.append(f"{cur} is not permitted by product {product.code}")
        if not errs and not review and future_p > 0 and not future:
            start = d["current_period_start"] or cutover
            try:
                sched = await osvc.schedule_for(db, version, amount=future_p, currency=cur, term=ints["remaining_installments"],
                                                frequency=r["frequency"].upper(), amortisation=r["amortisation"].upper(), rate=rate,
                                                grace_type="NONE", grace_periods=0, disbursement_date=start,
                                                first_due_date=d["next_due_date"], branch_id=branch.id)
                future = [{"due_date": date.fromisoformat(i["due_date"]), "payment_due_date": date.fromisoformat(i["payment_due_date"]),
                           "principal": Decimal(i["principal"]), "interest": Decimal(i["interest"])} for i in sched["installments"]]
            except Exception as e:  # engine refusal -> manual review, never a silent approximation
                review.append(f"the remaining schedule cannot be generated: {getattr(e, 'message', None) or e}")
        if not errs and future and m["interest_accrued"] > future[0]["interest"]:
            review.append("interest_accrued is more than the interest of the next installment")
        extras = _check_extras(ref, cur, coll_by.get(ref, []), guar_by.get(ref, []), errs)
        status = "ERROR" if errs else "REVIEW" if review else "OK"
        out.append({"collateral": extras[0], "guarantors": extras[1], "row": n, "legacy_loan_no": ref, "branch_code": r["branch_code"].upper(), "product_code": product.code if product else "",
                    "currency": cur, "status": status, "messages": errs + review, "data": r,
                    "future": [{"due_date": f["due_date"].isoformat(), "payment_due_date": (f.get("payment_due_date") or f["due_date"]).isoformat(),
                                "principal": str(f["principal"]), "interest": str(f["interest"])} for f in future] if status == "OK" else []})
    for ref in orphans:
        out.append({"row": 0, "legacy_loan_no": ref, "branch_code": "", "product_code": "", "currency": "", "status": "ERROR",
                    "messages": ["collateral or guarantor rows refer to a loan that is not on the Loans sheet"], "data": {}, "future": [],
                    "collateral": [], "guarantors": []})
    summary = summarise(out)
    return out, summary


def summarise(rows: list[dict]) -> dict:
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("OK", "REVIEW", "ERROR")}
    totals: dict[str, dict[str, str]] = {}
    acc: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for r in rows:
        if r["status"] != "OK":
            continue
        for k, _ in RECON:
            try:
                acc[r["currency"]][k] += Decimal(r["data"].get(k) or "0")
            except InvalidOperation:
                pass
    for cur, comps in acc.items():
        totals[cur] = {k: str(q2(v)) for k, v in comps.items()}
    ok_rows = [r for r in rows if r["status"] == "OK"]
    return {"rows": len(rows), **counts, "legacy_totals": totals,
            "collateral": sum(len(r.get("collateral") or []) for r in ok_rows),
            "guarantors": sum(len(r.get("guarantors") or []) for r in ok_rows)}


# ----------------------------------------------------------------------------- posting
async def post_batch(db: AsyncSession, batch: MigrationBatch, user_id: uuid.UUID) -> dict:
    from app.services import charges as chg
    from app.services import servicing as svc
    from app.services.common import get_system_settings, next_document_number

    products = {p.code: p for p in (await db.execute(select(LoanProduct).options(selectinload(LoanProduct.versions)))).scalars().all()}
    branches = {b.code.upper(): b for b in (await db.execute(select(Branch))).scalars().all()}
    from app.api.v1.products import current_version
    s = await get_system_settings(db)
    prefix = (s.number_prefixes or {}).get("CUSTOMER", "C")
    cut = batch.cutover_date
    loaded, borrowers_new = 0, 0
    rows = [dict(r) for r in batch.rows]
    for row in rows:
        if row["status"] != "OK":
            continue
        r = row["data"]
        cur = row["currency"]
        m = {k: (Decimal(r[k].replace(",", "")) if r.get(k) else ZERO) for k in MONEY}
        branch = branches[row["branch_code"]]
        product = products[row["product_code"]]
        version: LoanProductVersion = current_version(product, cut)
        # borrower: reuse by legacy customer code
        b = (await db.execute(select(Borrower).where(Borrower.legacy_ref == r["legacy_customer_code"]))).scalars().first()
        if b is None:
            b = Borrower(borrower_type=(r.get("borrower_type") or "INDIVIDUAL").upper(), branch_id=branch.id, status="ACTIVE",
                         name_en=r["borrower_name_en"], name_km=r.get("borrower_name_km") or None, phone=r["phone"],
                         preferred_lang="km", address={}, legacy_ref=r["legacy_customer_code"], created_by=user_id)
            b.customer_code = await next_document_number(db, "CUSTOMER", prefix=prefix, with_year=False, pad=5)
            db.add(b)
            await db.flush()
            borrowers_new += 1
        rate, freq, amort = Decimal(r["rate"]), r["frequency"].upper(), r["amortisation"].upper()
        term, disb = int(Decimal(r["original_term"])), date.fromisoformat(r["disbursement_date"][:10])
        future = [{"due_date": date.fromisoformat(f["due_date"]), "payment_due_date": date.fromisoformat(f["payment_due_date"]),
                   "principal": Decimal(f["principal"]), "interest": Decimal(f["interest"])} for f in row["future"]]
        oldest = date.fromisoformat(r["oldest_due_date"][:10]) if r.get("oldest_due_date") else None
        arrears = bool(m["overdue_principal"] or m["interest_due"] or m["fees_outstanding"] or m["penalties_outstanding"])
        inst_rows = []
        if arrears:
            due = oldest or cut
            inst_rows.append({"period_start": due, "due_date": due, "payment_due_date": due, "principal": m["overdue_principal"],
                              "interest": m["interest_due"], "fee": m["fees_outstanding"], "penalty": m["penalties_outstanding"], "billed": True})
        prev = date.fromisoformat(r["current_period_start"][:10]) if r.get("current_period_start") else cut
        for k, f in enumerate(future):
            inst_rows.append({"period_start": prev, "due_date": f["due_date"], "payment_due_date": f["payment_due_date"],
                              "principal": f["principal"], "interest": f["interest"], "fee": ZERO, "penalty": ZERO, "billed": False,
                              "interest_accrued": m["interest_accrued"] if k == 0 else ZERO})
            prev = f["due_date"]
        schedule = {"installments": [{"no": i + 1, "due_date": x["due_date"].isoformat(), "payment_due_date": x["payment_due_date"].isoformat(),
                                      "principal": str(q2(x["principal"])), "interest": str(q2(x["interest"])),
                                      "total": str(q2(x["principal"] + x["interest"]))} for i, x in enumerate(inst_rows)],
                    "total_principal": str(q2(sum((x["principal"] for x in inst_rows), ZERO))),
                    "total_interest": str(q2(sum((x["interest"] for x in inst_rows), ZERO))),
                    "regular_installment": str(q2(future[0]["principal"] + future[0]["interest"])) if future else "0.00",
                    "maturity_date": inst_rows[-1]["due_date"].isoformat() if inst_rows else cut.isoformat(),
                    "migrated": True}
        app = LoanApplication(borrower_id=b.id, branch_id=branch.id, product_id=product.id, product_version_id=version.id, status="MIGRATED",
                              amount=m["original_principal"], currency=cur, term=term, frequency=freq, amortisation=amort, rate=rate,
                              purpose=f"Migrated from legacy loan {row['legacy_loan_no']} (batch {batch.number})",
                              expected_disbursement_date=disb, approved_amount=m["original_principal"], approved_term=term,
                              approved_rate=rate, decided_at=datetime.now(timezone.utc), created_by=user_id)
        app.reference = await next_document_number(db, "APPLICATION", "APP")
        db.add(app)
        await db.flush()
        terms = {"application_reference": app.reference, "product_version_id": str(version.id), "product_version_no": version.version_no,
                 "customer_code": b.customer_code, "principal": str(m["original_principal"]), "currency": cur, "term": term, "rate": str(rate),
                 "rate_unit": version.rate_unit, "interest_method": version.interest_method, "amortisation": amort, "frequency": freq,
                 "day_count": version.day_count, "grace_type": "NONE", "grace_periods": 0, "fees": version.fees, "penalty": version.penalty,
                 "business_day_rule": version.business_day_rule,
                 "migration": {"batch": batch.number, "legacy_loan_no": row["legacy_loan_no"], "legacy_product": r["legacy_product_code"],
                               "cutover_date": cut.isoformat(), "legacy_dpd": int(Decimal(r["legacy_dpd"])) if r.get("legacy_dpd") else None,
                               "legacy_balances": {k: str(m[k]) for k, _ in RECON}}}
        loan = Loan(account_no=await next_document_number(db, "LOAN", "L", with_year=False), application_id=app.id, borrower_id=b.id,
                    branch_id=branch.id, product_version_id=version.id, status="ACTIVE", principal=m["original_principal"], currency=cur,
                    term=term, rate=rate, rate_unit=version.rate_unit, interest_method=version.interest_method, amortisation=amort,
                    frequency=freq, day_count=version.day_count, disbursement_date=disb,
                    first_due_date=future[0]["due_date"] if future else (oldest or cut), terms_version=1, terms_snapshot=terms,
                    schedule=schedule, legacy_ref=row["legacy_loan_no"], created_by=user_id)
        db.add(loan)
        await db.flush()
        app.loan_id = loan.id
        db.add(LoanStatusHistory(loan_id=loan.id, from_status=None, to_status="ACTIVE",
                                 reason=f"Migrated from legacy loan {row['legacy_loan_no']} (batch {batch.number})", created_by=user_id))
        waterfall = dict((version.delinquency or {}).get("waterfall") or svc.DEFAULT_WATERFALL)
        bal = LoanBalance(loan_id=loan.id, currency=cur, waterfall=waterfall, schedule_version=1, created_by=user_id,
                          principal_disbursed=m["original_principal"], principal_outstanding=ZERO, interest_accrued=ZERO, interest_due=ZERO,
                          interest_paid=ZERO, fees_outstanding=ZERO, penalties_outstanding=ZERO, unapplied=ZERO, amount_received=ZERO,
                          last_seq=0, accrued_to=cut, activated_on=cut, schedule_from=cut + timedelta(days=1))
        db.add(bal)
        for i, x in enumerate(inst_rows):
            db.add(LoanInstallment(loan_id=loan.id, schedule_version=1, no=i + 1, period_start=x["period_start"], due_date=x["due_date"],
                                   payment_due_date=x["payment_due_date"], principal=q2(x["principal"]), interest=q2(x["interest"]),
                                   fee=q2(x["fee"]), penalty=q2(x["penalty"]), interest_accrued=q2(x.get("interest_accrued", ZERO)),
                                   billed=x["billed"], created_by=user_id))
        await db.flush()
        ctx = await svc.load_ctx(db, loan, user_id)
        receivable = m["principal_outstanding"] + m["interest_accrued"] + m["interest_due"] + m["fees_outstanding"] + m["penalties_outstanding"]
        net = q2(receivable - m["unapplied"])
        lines = [dr("LOAN_PRINCIPAL", m["principal_outstanding"]), dr("INTEREST_RECEIVABLE", m["interest_accrued"] + m["interest_due"]),
                 dr("FEE_RECEIVABLE", m["fees_outstanding"]), dr("PENALTY_RECEIVABLE", m["penalties_outstanding"]),
                 cr("UNAPPLIED", m["unapplied"]), cr("MIGRATION_SUSPENSE", net) if net >= 0 else dr("MIGRATION_SUSPENSE", -net)]
        j = await ctx.journal(cut, "MIGRATION", batch.id, f"Opening balances from legacy loan {row['legacy_loan_no']} ({batch.number})", lines)
        jid = j.id if j else None
        first_future = len(inst_rows) - len(future) + 1
        for comp, key, no in (("PRINCIPAL", "principal_outstanding", None), ("INTEREST_DUE", "interest_due", 1 if arrears else None),
                              ("INTEREST_ACCRUED", "interest_accrued", first_future if future else None),
                              ("FEE", "fees_outstanding", 1 if arrears else None), ("PENALTY", "penalties_outstanding", 1 if arrears else None),
                              ("UNAPPLIED", "unapplied", None)):
            if m[key]:
                ctx.txn("MIGRATION", comp, m[key], cut, "MIGRATION", batch.id, installment_no=no, journal_id=jid,
                        note=f"Opening balance, legacy loan {row['legacy_loan_no']}")
        # legacy late fees already charged on the arrears row count as charged, so the rule does not charge them again
        rule = chg.penalty_rule(ctx)
        late = Decimal(str(((rule.get("late_fee") or {}).get("amount")) or "0"))
        if arrears and late > 0:
            pc = await chg._charge_row(ctx, 1, "LATE_FEE")
            pc.charged, pc.calculated_to, pc.rule = q2(late), cut, rule
        await _post_extras(db, row, loan, app, b, branch, cut, cur, user_id)
        row["loan_id"], row["account_no"] = str(loan.id), loan.account_no
        loaded += 1
    batch.rows = rows
    await db.flush()
    return {"loans": loaded, "borrowers_created": borrowers_new}


async def _post_extras(db: AsyncSession, row: dict, loan: Loan, app: LoanApplication, b: Borrower, branch: Branch, cut: date, cur: str,
                       user_id: uuid.UUID) -> None:
    """Pledged collateral (status PLEDGED, valuation, link) and active guarantees of a migrated loan."""
    from app.core.crypto import encrypt, normalise_id
    from app.models.collateral import CollateralAsset, CollateralLink, CollateralValuation, GuaranteeLink, Guarantor
    from app.services.common import next_document_number

    note = f"Migrated with legacy loan {row['legacy_loan_no']}"
    for c in row.get("collateral") or []:
        value = Decimal(c["value"]) if c.get("value") else None
        vd = date.fromisoformat(c["valuation_date"]) if c.get("valuation_date") else cut
        a = CollateralAsset(code=await next_document_number(db, "COLLATERAL", "CL", with_year=False), collateral_type=c["collateral_type"],
                            identifier=c["identifier"], description=c["description"], owner_name=c["owner_name"],
                            owner_borrower_id=b.id if c["owner_name"].strip().lower() == (b.name_en or "").strip().lower() else None,
                            branch_id=branch.id, location=c.get("location") or None, status="PLEDGED", current_value=value,
                            currency=cur if value is not None else None, valued_on=vd if value is not None else None, created_by=user_id)
        db.add(a)
        await db.flush()
        if value is not None:
            db.add(CollateralValuation(asset_id=a.id, value=value, currency=cur, valuation_date=vd, method="MARKET_COMPARISON",
                                       valuer="Legacy system", note=note, created_by=user_id))
        db.add(CollateralLink(asset_id=a.id, application_id=app.id, loan_id=loan.id, pledged_value=value or ZERO, currency=cur,
                              status="PLEDGED", created_by=user_id))
    for g in row.get("guarantors") or []:
        idn = g.get("id_number") or ""
        gu = Guarantor(branch_id=branch.id, name_en=g["name_en"], name_km=g.get("name_km") or None, phone=g["phone"],
                       id_type=g.get("id_type") or None, id_number_enc=encrypt(normalise_id(idn)) if idn else None,
                       id_last4=normalise_id(idn)[-4:] if idn else None, created_by=user_id)
        db.add(gu)
        await db.flush()
        amount = Decimal(g["amount"]) if g.get("amount") else None
        db.add(GuaranteeLink(guarantor_id=gu.id, application_id=app.id, loan_id=loan.id, relationship_=g["relationship"], amount=amount,
                             currency=cur, scope="LIMITED" if amount is not None else "FULL", status="ACTIVE", created_by=user_id))
    await db.flush()


# ----------------------------------------------------------------------------- reconciliation
async def suspense_code(db: AsyncSession) -> Optional[str]:
    m = (await db.execute(select(AccountMapping).where(AccountMapping.key == "MIGRATION_SUSPENSE", AccountMapping.product_id.is_(None))))
    row = m.scalars().first()
    return row.account_code if row else None


async def suspense_balance(db: AsyncSession) -> dict[str, str]:
    """Credit balance of the migration suspense account by currency; must be zero before sign-off."""
    code = await suspense_code(db)
    if not code:
        return {}
    rows = (await db.execute(select(JournalEntry.currency, func.sum(JournalLine.credit) - func.sum(JournalLine.debit))
                             .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                             .where(JournalLine.account_code == code, JournalEntry.status.in_(("POSTED", "REVERSED")))
                             .group_by(JournalEntry.currency))).all()
    return {cur: str(q2(v or 0)) for cur, v in rows}


async def reconciliation(db: AsyncSession, batch: MigrationBatch) -> dict:
    """§20.7: by loan, branch and product, legacy vs system; plus suspense and the ledger chain (AC-19)."""
    from app.services import servicing as svc
    ids = [uuid.UUID(r["loan_id"]) for r in batch.rows if r.get("loan_id")]
    loans = {l.id: l for l in (await db.execute(select(Loan).where(Loan.id.in_(ids or [uuid.UUID(int=0)])))).scalars().all()}
    bals = {b.loan_id: b for b in (await db.execute(select(LoanBalance).where(LoanBalance.loan_id.in_(ids or [uuid.UUID(int=0)])))).scalars().all()}
    by_loan, diffs = [], 0
    agg: dict[tuple, dict] = {}
    for r in batch.rows:
        if not r.get("loan_id"):
            continue
        lid = uuid.UUID(r["loan_id"])
        bal = bals.get(lid)
        loan = loans.get(lid)
        legacy = (loan.terms_snapshot.get("migration") or {}).get("legacy_balances", {}) if loan else {}
        comps = []
        for k, f in RECON:
            lg, sy = Decimal(legacy.get(k, "0")), q2(getattr(bal, f)) if bal else ZERO
            comps.append({"component": k, "legacy": str(q2(lg)), "system": str(sy), "difference": str(q2(sy - lg))})
            if sy != lg:
                diffs += 1
            for key in (("branch", r["branch_code"], r["currency"]), ("product", r["product_code"], r["currency"])):
                a = agg.setdefault(key, {"loans": set(), "legacy": defaultdict(lambda: ZERO), "system": defaultdict(lambda: ZERO)})
                a["loans"].add(lid)
                a["legacy"][k] += lg
                a["system"][k] += sy
        dpd_now = None
        if loan and bal:
            ctx = await svc.load_ctx(db, loan, None)
            dpd_now = svc.dpd(ctx.insts, batch.cutover_date, tolerance=ctx.tolerance)
        legacy_dpd = (loan.terms_snapshot.get("migration") or {}).get("legacy_dpd") if loan else None
        by_loan.append({"legacy_loan_no": r["legacy_loan_no"], "account_no": r.get("account_no"), "branch": r["branch_code"],
                        "product": r["product_code"], "currency": r["currency"], "components": comps,
                        "dpd_at_cutover": dpd_now, "legacy_dpd": legacy_dpd,
                        "balanced": all(Decimal(c["difference"]) == 0 for c in comps)})

    def group(kind: str) -> list[dict]:
        out = []
        for (k, name, cur), a in sorted(agg.items()):
            if k != kind:
                continue
            out.append({kind: name, "currency": cur, "loans": len(a["loans"]),
                        "components": [{"component": c, "legacy": str(q2(a["legacy"][c])), "system": str(q2(a["system"][c])),
                                        "difference": str(q2(a["system"][c] - a["legacy"][c]))} for c, _ in RECON]})
        return out

    jr = (await db.execute(select(JournalEntry.currency, func.count(), func.sum(JournalEntry.total))
                           .where(JournalEntry.source_type == "MIGRATION", JournalEntry.source_id == batch.id)
                           .group_by(JournalEntry.currency))).all()
    susp = await suspense_balance(db)
    chain = await svc.reconcile(db)
    return {"batch": batch.number, "cutover_date": batch.cutover_date.isoformat(), "loans": len(by_loan), "loan_differences": diffs,
            "dpd_mismatches": sum(1 for x in by_loan if x["legacy_dpd"] is not None and x["dpd_at_cutover"] != x["legacy_dpd"]),
            "by_loan": by_loan, "by_branch": group("branch"), "by_product": group("product"),
            "opening_journals": [{"currency": c, "count": n, "total": str(q2(t or 0))} for c, n, t in jr],
            "suspense": susp, "suspense_zero": all(Decimal(v) == 0 for v in susp.values()),
            "ledger_chain_balanced": chain["balanced"], "legacy_totals": batch.summary.get("legacy_totals", {}),
            "ready_for_sign_off": diffs == 0 and chain["balanced"] and all(Decimal(v) == 0 for v in susp.values())}
