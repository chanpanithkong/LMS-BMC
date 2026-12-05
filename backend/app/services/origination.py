"""Shared origination logic: schedules from application terms, affordability (§6.7), documents (BR-APP-002),
policy exceptions (BR-CRA-003) and approval routing (FR-CRA-007/008)."""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import Branch
from app.models.borrowers import Borrower
from app.models.documents import Document, DocumentCategory
from app.models.origination import LoanApplication
from app.models.products import LoanProductVersion

CENT = Decimal("0.01")
# Illustrative defaults from §6.7 when a product does not configure its own thresholds (BR-CRA-001).
DEFAULT_MAX_DSR = Decimal("50")
DEFAULT_MAX_CAPACITY = Decimal("70")
RULE_SET = "lms-rules-1.0"


def pct(v) -> str:
    """Rate for messages: 26.0000 -> 26, 18.5000 -> 18.5."""
    d = Decimal(str(v)).normalize()
    return f"{d:f}"


def q2(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


async def schedule_for(db: AsyncSession, version: LoanProductVersion, *, amount: Decimal, currency: str, term: int,
                       frequency: str, amortisation: str, rate: Decimal, grace_type: str, grace_periods: int,
                       disbursement_date: date, first_due_date: Optional[date], branch_id: uuid.UUID) -> dict:
    """Schedule from the server engine using the product version and the branch holiday calendar."""
    from app.api.v1.products import PreviewBody, run_preview

    branch = (await db.execute(select(Branch).where(Branch.id == branch_id))).scalar_one_or_none()
    body = PreviewBody(principal=amount, currency=currency, term=term, annual_rate=rate, rate_unit=version.rate_unit,
                       interest_method=version.interest_method, amortisation=amortisation, day_count=version.day_count,
                       frequency=frequency, disbursement_date=disbursement_date, first_due_date=first_due_date,
                       grace_type=grace_type, grace_periods=grace_periods, product_version_id=version.id,
                       calendar_code=(branch.calendar_code if branch else None) or "KH-DEFAULT")
    return await run_preview(db, body, None)  # type: ignore[arg-type]


def monthly_equivalent(schedule: dict, frequency: str, term: int) -> Decimal:
    """Proposed installment as a monthly amount for DSR (FR-CRA-002).

    Monthly loans use the regular installment (AT-CRA-03). Other frequencies are converted
    (weekly x 52/12, two-weekly x 26/12, quarterly / 3); payment at maturity spreads the total over the term months.
    """
    inst = Decimal(schedule["regular_installment"])
    if frequency == "MONTHLY":
        return q2(inst)
    if frequency == "WEEKLY":
        return q2(inst * 52 / 12)
    if frequency == "BIWEEKLY":
        return q2(inst * 26 / 12)
    if frequency == "QUARTERLY":
        return q2(inst / 3)
    return q2(Decimal(schedule["total_payment"]) / max(term, 1))


def affordability(income: Decimal, expenses: Decimal, existing: Decimal, proposed: Decimal) -> dict:
    """§6.7 default metrics: NDI = income - expenses - existing installments; DSR = (existing + proposed) / income;
    capacity = proposed / NDI."""
    ndi = q2(income - expenses - existing)
    dsr = q2((existing + proposed) * 100 / income) if income > 0 else None
    cap = q2(proposed * 100 / ndi) if ndi > 0 else None
    return {"net_disposable_income": ndi, "dsr_pct": dsr, "capacity_pct": cap, "proposed_installment": q2(proposed)}


def suggested_grade(dsr: Optional[Decimal], cap: Optional[Decimal]) -> str:
    """FR-CRA-005 internal scheme A (lowest risk) .. E. The analyst assigns the final grade."""
    if dsr is None or cap is None:
        return "E"
    if dsr <= 30 and cap <= 40:
        return "A"
    if dsr <= 40 and cap <= 55:
        return "B"
    if dsr <= 50 and cap <= 70:
        return "C"
    if dsr <= 60:
        return "D"
    return "E"


async def usd_equivalent(db: AsyncSession, amount: Decimal, currency: str, on: Optional[date] = None) -> Decimal:
    if currency == "USD":
        return amount
    from app.api.v1.org import rate_on

    r = await rate_on(db, on or date.today(), "USD", currency)
    if not r:
        return amount
    return q2(amount / Decimal(r.rate))


def required_role(version: LoanProductVersion, amount_usd: Decimal) -> Optional[str]:
    """Product approval matrix: the first level whose ceiling covers the amount (FR-CRA-008)."""
    for row in sorted(version.approval_matrix or [], key=lambda r: Decimal(str(r.get("max_amount_usd", "0")))):
        if amount_usd <= Decimal(str(row.get("max_amount_usd", "0"))):
            return row.get("level")
    rows = version.approval_matrix or []
    return rows[-1].get("level") if rows else None


async def document_checklist(db: AsyncSession, app: LoanApplication, version: LoanProductVersion) -> list[dict]:
    """BR-APP-002: each required category is provided (application or borrower file) or waived."""
    required = list(version.required_documents or [])
    if not required:
        return []
    cats = {c.code: c for c in (await db.execute(select(DocumentCategory).where(DocumentCategory.code.in_(required)))).scalars().all()}
    docs = (await db.execute(
        select(Document).where(
            ((Document.entity_type == "APPLICATION") & (Document.entity_id == app.id))
            | ((Document.entity_type == "BORROWER") & (Document.entity_id == app.borrower_id))
        )
    )).scalars().all()
    waived = {w["code"]: w for w in (app.document_waivers or [])}
    out = []
    for code in required:
        cat = cats.get(code)
        have = [d for d in docs if cat and d.category_id == cat.id]
        out.append({
            "code": code, "name_en": cat.name_en if cat else code, "name_km": cat.name_km if cat else None,
            "provided": bool(have), "waived": code in waived, "waiver": waived.get(code),
            "documents": [{"id": str(d.id), "title": d.title, "entity_type": d.entity_type} for d in have],
        })
    return out


def missing_documents(checklist: list[dict]) -> list[str]:
    return [c["code"] for c in checklist if not c["provided"] and not c["waived"]]


def _age(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


async def detect_exceptions(db: AsyncSession, app: LoanApplication, version: LoanProductVersion, borrower: Borrower,
                            *, dsr: Optional[Decimal] = None, capacity: Optional[Decimal] = None) -> list[dict]:
    """BR-CRA-003: deviations from product policy (rate, eligibility, DSR, collateral, guarantors).

    Amount and term outside product limits are hard errors at submission (AT-APP-01), not exceptions.
    """
    from app.models.collateral import CollateralLink, GuaranteeLink

    found: list[dict] = []

    def add(code, msg, km):
        found.append({"code": code, "message": msg, "message_km": km})

    rate = Decimal(app.rate)
    if not (Decimal(version.min_rate) <= rate <= Decimal(version.max_rate)):
        lo, hi = pct(version.min_rate), pct(version.max_rate)
        add("RATE_OUT_OF_RANGE", f"Rate {pct(rate)} % is outside the product range {lo}–{hi} %",
            f"អត្រា {pct(rate)} % នៅក្រៅចន្លោះផលិតផល {lo}–{hi} %")
    elig = version.eligibility or {}
    types = elig.get("borrower_types") or []
    if types and borrower.borrower_type not in types:
        add("BORROWER_TYPE_NOT_ELIGIBLE", f"{borrower.borrower_type.title()} borrowers are not eligible for this product",
            "ប្រភេទអ្នកខ្ចីនេះមិនមានសិទ្ធិសម្រាប់ផលិតផលនេះ")
    if borrower.date_of_birth and (elig.get("min_age") or elig.get("max_age")):
        age = _age(borrower.date_of_birth, app.expected_disbursement_date)
        if elig.get("min_age") and age < int(elig["min_age"]) or elig.get("max_age") and age > int(elig["max_age"]):
            add("AGE_NOT_ELIGIBLE", f"Borrower age {age} is outside {elig.get('min_age', '-')}–{elig.get('max_age', '-')}",
                f"អាយុអ្នកខ្ចី {age} នៅក្រៅលក្ខខណ្ឌ")
    if elig.get("min_monthly_income_usd"):
        inc_usd = await usd_equivalent(db, Decimal(app.monthly_income), app.currency)
        if inc_usd < Decimal(str(elig["min_monthly_income_usd"])):
            add("INCOME_BELOW_MINIMUM", f"Monthly income {inc_usd} USD is below the product minimum {elig['min_monthly_income_usd']} USD",
                "ចំណូលប្រចាំខែទាបជាងអប្បបរមារបស់ផលិតផល")
    max_dsr = Decimal(str(elig.get("max_dsr_pct", DEFAULT_MAX_DSR)))
    if dsr is not None and dsr > max_dsr:
        add("DSR_ABOVE_LIMIT", f"DSR {dsr} % is above the policy limit {max_dsr} %", f"DSR {dsr} % លើសដែនកំណត់ {max_dsr} %")

    coll = version.collateral or {}
    links = (await db.execute(select(CollateralLink).where(CollateralLink.application_id == app.id,
                                                            CollateralLink.status.in_(("PROPOSED", "PLEDGED"))))).scalars().all()
    if coll.get("required"):
        if not links:
            add("COLLATERAL_MISSING", "This product requires collateral", "ផលិតផលនេះតម្រូវឱ្យមានទ្រព្យធានា")
        else:
            pledged = sum((Decimal(l.pledged_value) if l.currency == app.currency else
                           await usd_equivalent(db, Decimal(l.pledged_value), l.currency) for l in links), Decimal(0))
            need = Decimal(str(coll.get("min_coverage_pct", "0")))
            cov = q2(pledged * 100 / Decimal(app.amount)) if app.amount else Decimal(0)
            if need and cov < need:
                add("COVERAGE_BELOW_MINIMUM", f"Collateral coverage {cov} % is below the product minimum {need} %",
                    f"ការគ្របដណ្តប់ទ្រព្យធានា {cov} % ទាបជាងអប្បបរមា {need} %")
    g = version.guarantor or {}
    if g.get("required") or int(g.get("min_count", 0) or 0) > 0:
        n = (await db.execute(select(GuaranteeLink).where(GuaranteeLink.application_id == app.id,
                                                           GuaranteeLink.status.in_(("PROPOSED", "APPROVED", "ACTIVE"))))).scalars().all()
        need_n = max(int(g.get("min_count", 1) or 1), 1)
        if len(n) < need_n:
            add("GUARANTOR_MISSING", f"This product requires {need_n} guarantor(s)", f"ផលិតផលនេះតម្រូវឱ្យមានអ្នកធានា {need_n} នាក់")
    return found


def rule_results(version: LoanProductVersion, metrics: dict, exceptions: list[dict]) -> list[dict[str, Any]]:
    """FR-CRA-004: rule outcomes PASS / WARN / FAIL, stored with the rule set and product version."""
    elig = version.eligibility or {}
    max_dsr = Decimal(str(elig.get("max_dsr_pct", DEFAULT_MAX_DSR)))
    max_cap = Decimal(str(elig.get("max_capacity_pct", DEFAULT_MAX_CAPACITY)))
    out = []
    dsr, cap = metrics.get("dsr_pct"), metrics.get("capacity_pct")
    out.append({"rule": "DSR", "threshold": str(max_dsr), "value": str(dsr) if dsr is not None else None,
                "result": "FAIL" if dsr is None or dsr > max_dsr else ("WARN" if dsr > max_dsr - 10 else "PASS")})
    out.append({"rule": "REPAYMENT_CAPACITY", "threshold": str(max_cap), "value": str(cap) if cap is not None else None,
                "result": "FAIL" if cap is None or cap > max_cap else ("WARN" if cap > max_cap - 10 else "PASS")})
    ndi = metrics.get("net_disposable_income")
    out.append({"rule": "POSITIVE_NDI", "threshold": "0", "value": str(ndi), "result": "PASS" if ndi and ndi > 0 else "FAIL"})
    for e in exceptions:
        if e["code"] != "DSR_ABOVE_LIMIT":
            out.append({"rule": e["code"], "threshold": None, "value": None, "result": "FAIL", "message": e["message"]})
    return out
