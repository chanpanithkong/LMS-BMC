"""AGR: data snapshots and PDF rendering for loan documents (FR-AGR-001..004, FR-AGR-007).

The PDF is rendered from an approved template version and a data snapshot taken from the loan's approved terms and
schedule, so the document always equals the approved terms (AT-AGR-02). Placeholders look like {{principal}}.
"""
import hashlib
import os
import re
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fpdf import FPDF
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.models.auth import Branch
from app.models.borrowers import Borrower
from app.models.collateral import CollateralAsset, CollateralLink, GuaranteeLink, Guarantor
from app.models.origination import ApplicationCondition, DocumentTemplate, Loan
from app.services.common import get_system_settings

METHOD = {"REDUCING": ("reducing balance", "លើសមតុល្យថយ"), "FLAT": ("flat rate", "អត្រាថេរ"),
          "SIMPLE": ("simple interest", "ការប្រាក់សាមញ្ញ")}
FREQ = {"WEEKLY": ("weekly", "ប្រចាំសប្តាហ៍"), "BIWEEKLY": ("every two weeks", "រៀងរាល់ពីរសប្តាហ៍"),
        "MONTHLY": ("monthly", "ប្រចាំខែ"), "QUARTERLY": ("quarterly", "ប្រចាំត្រីមាស"), "AT_MATURITY": ("at maturity", "ពេលដល់កំណត់")}
TITLES = {
    "LOAN_AGREEMENT": ("Loan Agreement", "កិច្ចសន្យាខ្ចីប្រាក់"),
    "REPAYMENT_SCHEDULE": ("Repayment Schedule", "តារាងសងប្រាក់"),
    "DISBURSEMENT_AUTHORISATION": ("Disbursement Authorisation", "ការអនុញ្ញាតបញ្ចេញប្រាក់"),
    "BORROWER_ACKNOWLEDGEMENT": ("Borrower Acknowledgement", "សេចក្តីទទួលស្គាល់របស់អ្នកខ្ចី"),
    "COLLATERAL_RECEIPT": ("Collateral Receipt", "បង្កាន់ដៃទទួលទ្រព្យធានា"),
    "GUARANTOR_AGREEMENT": ("Guarantor Agreement", "កិច្ចសន្យាធានា"),
}
PLACEHOLDERS = (
    "company_name", "branch_name", "account_no", "application_reference", "customer_code", "borrower_name",
    "borrower_name_km", "borrower_address", "borrower_id", "borrower_phone", "principal", "currency", "rate",
    "rate_unit", "interest_method", "interest_method_km", "term", "frequency", "frequency_km", "installment",
    "last_installment", "installment_count", "first_due_date", "maturity_date", "total_interest", "total_repayment",
    "disbursement_date", "fees", "penalty", "collateral", "guarantors", "conditions", "today", "document_version",
)


def money(v: Any, currency: str) -> str:
    d = Decimal(str(v))
    return f"{d:,.0f}" if currency == "KHR" else f"{d:,.2f}"


def dmy(iso: Optional[str]) -> str:
    if not iso:
        return "—"
    y, m, d = iso[:10].split("-")
    return f"{d}/{m}/{y}"


async def build_snapshot(db: AsyncSession, loan: Loan) -> dict:
    """Everything the document shows, frozen with the generated version (FR-AGR-004)."""
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    br = (await db.execute(select(Branch).where(Branch.id == loan.branch_id))).scalar_one_or_none()
    s = await get_system_settings(db)
    cur = loan.currency
    sch = loan.schedule
    rows = sch.get("installments", [])
    coll = (await db.execute(select(CollateralLink, CollateralAsset).join(CollateralAsset, CollateralAsset.id == CollateralLink.asset_id)
                             .where(CollateralLink.loan_id == loan.id, CollateralLink.status == "PLEDGED"))).all()
    guar = (await db.execute(select(GuaranteeLink, Guarantor).join(Guarantor, Guarantor.id == GuaranteeLink.guarantor_id)
                             .where(GuaranteeLink.loan_id == loan.id, GuaranteeLink.status == "ACTIVE"))).all()
    conds = (await db.execute(select(ApplicationCondition).where(ApplicationCondition.application_id == loan.application_id))).scalars().all()
    t = loan.terms_snapshot
    fees = "; ".join(f"{f['code'].title()} {f['value']}{' %' if f['basis'] == 'PERCENT' else ' ' + (f.get('currency') or cur)}"
                     for f in t.get("fees", [])) or "None"
    pen = t.get("penalty") or {}
    penalty = (f"{pen.get('daily_rate_pct')} % per day on overdue amounts after {pen.get('grace_days', 0)} grace days"
               if pen.get("daily_rate_pct") else "None")
    addr = b.address or {}
    org = s.org_name_en
    return {
        "company_name": org, "branch_name": br.name_en if br else "", "account_no": loan.account_no,
        "application_reference": t.get("application_reference"), "customer_code": b.customer_code,
        "borrower_name": b.name_en, "borrower_name_km": b.name_km or "",
        "borrower_address": ", ".join(str(addr[k]) for k in ("house", "street", "village", "commune", "district", "province") if addr.get(k)),
        "borrower_id": crypto.mask(b.id_last4) or "—", "borrower_phone": b.phone,
        "principal": money(loan.principal, cur), "currency": cur, "rate": f"{Decimal(loan.rate).normalize():f}",
        "rate_unit": "per month" if loan.rate_unit == "MONTHLY" else "per year",
        "interest_method": METHOD.get(loan.interest_method, (loan.interest_method,))[0],
        "interest_method_km": METHOD.get(loan.interest_method, ("", ""))[1],
        "term": loan.term, "frequency": FREQ.get(loan.frequency, (loan.frequency,))[0],
        "frequency_km": FREQ.get(loan.frequency, ("", ""))[1],
        "installment": money(sch.get("regular_installment", "0"), cur),
        "last_installment": money(rows[-1]["total"], cur) if rows else "—", "installment_count": len(rows),
        "first_due_date": dmy(rows[0]["due_date"]) if rows else "—", "maturity_date": dmy(sch.get("maturity_date")),
        "total_interest": money(sch.get("total_interest", "0"), cur), "total_repayment": money(sch.get("total_payment", "0"), cur),
        "disbursement_date": dmy(loan.disbursement_date.isoformat()), "fees": fees, "penalty": penalty,
        "collateral": "; ".join(f"{a.code} {a.collateral_type.replace('_', ' ').title()} {a.identifier} — pledged {money(l.pledged_value, l.currency)} {l.currency}"
                                for l, a in coll) or "None",
        "guarantors": "; ".join(f"{g.name_en} ({l.relationship_})" for l, g in guar) or "None",
        "conditions": "; ".join(f"{c.text} [{c.stage.replace('_', ' ').lower()}]" for c in conds) or "None",
        "today": dmy(date.today().isoformat()), "terms_version": loan.terms_version,
        "schedule": [{"no": r["no"], "due_date": dmy(r["due_date"]), "pay_by": dmy(r["payment_due_date"]),
                      "principal": money(r["principal"], cur), "interest": money(r["interest"], cur),
                      "total": money(r["total"], cur), "closing": money(r["closing"], cur)} for r in rows],
        "guarantor_names": [g.name_en for _, g in guar],
    }


def fill(text: str, data: dict) -> str:
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(data.get(m.group(1), m.group(0))), text or "")


_FONT_CANDIDATES = [
    os.path.join(os.path.dirname(__file__), "..", "assets", "NotoSansKhmer-Regular.ttf"),
    "/usr/share/fonts/truetype/noto/NotoSansKhmer-Regular.ttf",
    "/usr/share/fonts/truetype/khmeros/KhmerOS.ttf",
    "C:/Windows/Fonts/KhmerOS.ttf",
    "C:/Windows/Fonts/KhmerUI.ttf",
]


def _pdf() -> tuple[FPDF, str, bool]:
    pdf = FPDF("P", "mm", "A4")
    pdf.set_auto_page_break(True, 14)
    pdf.set_margins(14, 14, 14)
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                pdf.add_font("Doc", "", path)
                pdf.add_font("Doc", "B", path)
                try:
                    pdf.set_text_shaping(True)  # Khmer needs shaping (uharfbuzz)
                except Exception:
                    pass
                return pdf, "Doc", True
            except Exception:
                continue
    return pdf, "Helvetica", False


def render_pdf(doc_type: str, language: str, template: DocumentTemplate, data: dict, version_no: int) -> bytes:
    pdf, font, khmer = _pdf()
    show_km = khmer and language in ("KM", "BILINGUAL")
    show_en = language in ("EN", "BILINGUAL") or not show_km

    def txt(s: str) -> str:
        return s if khmer else s.encode("latin-1", "replace").decode("latin-1")

    pdf.add_page()
    w = pdf.w - pdf.l_margin - pdf.r_margin
    pdf.set_font(font, "B", 13)
    pdf.cell(w, 7, txt(data["company_name"]), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font, "", 9)
    pdf.cell(w, 5, txt(f"{data['branch_name']} · Account {data['account_no']} · Application {data['application_reference']}"),
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font(font, "B", 14)
    t_en, t_km = TITLES.get(doc_type, (doc_type.title(), ""))
    if show_km:
        pdf.cell(w, 8, template.title_km or t_km, align="C", new_x="LMARGIN", new_y="NEXT")
    if show_en:
        pdf.cell(w, 8, txt(template.title_en or t_en), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # Key terms (FR-AGR-003)
    pdf.set_font(font, "", 9.5)
    terms = [
        ("Borrower", f"{data['borrower_name']} {data['borrower_name_km']} ({data['customer_code']}), ID {data['borrower_id']}"),
        ("Address", data["borrower_address"] or "—"),
        ("Principal", f"{data['principal']} {data['currency']}"),
        ("Interest", f"{data['rate']} % {data['rate_unit']}, {data['interest_method']}"),
        ("Repayment", f"{data['installment_count']} {data['frequency']} installments of {data['installment']} {data['currency']}"
                      f" (last {data['last_installment']}), first due {data['first_due_date']}, maturity {data['maturity_date']}"),
        ("Total interest / repayment", f"{data['total_interest']} / {data['total_repayment']} {data['currency']}"),
        ("Fees", data["fees"]), ("Penalty", data["penalty"]), ("Collateral", data["collateral"]),
        ("Guarantors", data["guarantors"]), ("Conditions", data["conditions"]),
    ]
    for k, v in terms:
        pdf.set_font(font, "B", 9.5)
        pdf.cell(44, 5.5, txt(k))
        pdf.set_font(font, "", 9.5)
        pdf.multi_cell(w - 44, 5.5, txt(str(v)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    for body in ([template.body_km] if show_km and template.body_km else []) + ([template.body_en] if show_en else []):
        for para in fill(body, data).split("\n\n"):
            if para.strip():
                pdf.multi_cell(w, 5.2, txt(para.strip()), new_x="LMARGIN", new_y="NEXT")
                pdf.ln(1.5)

    if doc_type in ("LOAN_AGREEMENT", "REPAYMENT_SCHEDULE", "BORROWER_ACKNOWLEDGEMENT"):
        pdf.ln(2)
        pdf.set_font(font, "B", 10.5)
        pdf.cell(w, 6, txt("Repayment schedule" + (" / តារាងសងប្រាក់" if show_km else "")), new_x="LMARGIN", new_y="NEXT")
        cols = [("#", 10), ("Due date", 26), ("Pay by", 26), ("Principal", 30), ("Interest", 28), ("Total", 30), ("Balance", w - 150)]
        pdf.set_font(font, "B", 8.5)
        pdf.set_fill_color(236, 242, 240)
        for name, cw in cols:
            pdf.cell(cw, 6, name, border=1, fill=True, align="C")
        pdf.ln()
        pdf.set_font(font, "", 8.5)
        for r in data["schedule"]:
            vals = [str(r["no"]), r["due_date"], r["pay_by"], r["principal"], r["interest"], r["total"], r["closing"]]
            for (name, cw), val in zip(cols, vals):
                pdf.cell(cw, 5.5, val, border=1, align="R" if name not in ("#", "Due date", "Pay by") else "C")
            pdf.ln()

    # Signature fields
    pdf.ln(8)
    signers = ["Borrower" + (" / អ្នកខ្ចី" if show_km else ""), "For the lender" + (" / តំណាងអ្នកឱ្យខ្ចី" if show_km else "")]
    signers += [f"Guarantor: {n}" for n in data.get("guarantor_names", [])]
    pdf.set_font(font, "", 9.5)
    col = w / 2
    block = ((len(signers) + 1) // 2) * 18 + 22 + 10  # signature rows + footer
    if pdf.get_y() + block > pdf.page_break_trigger:
        pdf.add_page()  # keep the signature block together instead of breaking inside it
    for i, s in enumerate(signers):
        if i % 2 == 0 and i:
            pdf.ln(18)
        x = pdf.l_margin + (i % 2) * col
        y = pdf.get_y()
        pdf.line(x + 4, y + 12, x + col - 8, y + 12)
        pdf.set_xy(x + 4, y + 13)
        pdf.cell(col - 12, 5, txt(f"{s}   Date: ____/____/______"))
        pdf.set_xy(x, y)
    pdf.ln(22)
    pdf.set_font(font, "", 7.5)
    pdf.multi_cell(w, 4, txt(f"Document {doc_type} v{version_no} · template v{template.version_no} ({template.language}) · "
                             f"terms v{data['terms_version']} · {data['account_no']} · generated {data['today']}"),
                   new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
