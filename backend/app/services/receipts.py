"""FR-PAY-007 / PG-15: bilingual numbered receipt with allocation by component and remaining balances.
Reprints carry a COPY mark; reversed payments are stamped REVERSED."""
from app.services.agreements import _pdf, dmy, money

COMP = {"PENALTY": ("Penalty", "ប្រាក់ពិន័យ"), "FEE": ("Fees", "កម្រៃ"), "INTEREST": ("Interest", "ការប្រាក់"),
        "PRINCIPAL": ("Principal", "ប្រាក់ដើម"), "UNAPPLIED": ("Held as unapplied credit", "ប្រាក់មិនទាន់កាត់កង")}
METHOD = {"CASH": ("Cash", "សាច់ប្រាក់"), "BANK_TRANSFER": ("Bank transfer", "ផ្ទេរតាមធនាគារ"), "WALLET": ("Mobile wallet", "កាបូបអេឡិចត្រូនិក")}


def render_receipt(data: dict, copy: bool) -> bytes:
    pdf, font, khmer = _pdf()

    def t(s: str) -> str:
        return s if khmer else s.encode("latin-1", "replace").decode("latin-1")

    def bi(en: str, km: str) -> str:
        return f"{en} / {km}" if khmer else en

    cur = data["currency"]
    pdf.add_page()
    w = pdf.w - pdf.l_margin - pdf.r_margin
    pdf.set_font(font, "B", 13)
    pdf.cell(w, 7, t(data["company_name"]), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font, "", 9)
    pdf.cell(w, 5, t(data["branch_name"]), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font(font, "B", 15)
    pdf.cell(w, 9, t(bi("Repayment Receipt", "បង្កាន់ដៃទទួលប្រាក់សង")), align="C", new_x="LMARGIN", new_y="NEXT")
    if copy or data["status"] != "COMPLETED":
        pdf.set_text_color(190, 40, 40)
        pdf.set_font(font, "B", 12)
        marks = (["COPY / ច្បាប់ចម្លង" if khmer else "COPY"] if copy else []) + \
                ([("REVERSED / បានបង្វិល" if khmer else "REVERSED")] if data["status"] != "COMPLETED" else [])
        pdf.cell(w, 7, t("  ·  ".join(marks)), align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
    pdf.ln(2)
    pdf.set_font(font, "", 10)
    rows = [
        (bi("Receipt no.", "លេខបង្កាន់ដៃ"), data["receipt_no"]),
        (bi("Payment date", "ថ្ងៃបង់"), dmy(data["value_date"])),
        (bi("Borrower", "អ្នកខ្ចី"), f"{data['borrower_name']} {data['borrower_name_km'] or ''} ({data['customer_code']})"),
        (bi("Loan account", "គណនីកម្ចី"), data["account_no"]),
        (bi("Method", "វិធីបង់"), bi(*METHOD.get(data["method"], (data["method"], data["method"])))),
        (bi("Reference", "លេខយោង"), data.get("external_reference") or "—"),
        (bi("Amount received", "ទឹកប្រាក់ទទួល"), f"{money(data['amount'], cur)} {cur}"),
    ]
    for k, v in rows:
        pdf.set_font(font, "B", 10)
        pdf.cell(62, 6.5, t(k))
        pdf.set_font(font, "", 10)
        pdf.multi_cell(w - 62, 6.5, t(str(v)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font(font, "B", 10.5)
    pdf.cell(w, 6, t(bi("Allocation", "ការបែងចែក")), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font, "B", 9)
    pdf.set_fill_color(236, 242, 240)
    cols = [(bi("Installment", "វគ្គ"), 40), (bi("Component", "ផ្នែក"), w - 90), (bi("Amount", "ទឹកប្រាក់"), 50)]
    for name, cw in cols:
        pdf.cell(cw, 6.5, t(name), border=1, fill=True, align="C")
    pdf.ln()
    pdf.set_font(font, "", 9.5)
    for a in data["allocations"]:
        pdf.cell(40, 6, str(a["installment_no"] or "—"), border=1, align="C")
        pdf.cell(w - 90, 6, t(bi(*COMP.get(a["component"], (a["component"], a["component"])))), border=1)
        pdf.cell(50, 6, money(a["amount"], cur), border=1, align="R")
        pdf.ln()
    pdf.ln(3)
    b = data.get("balances_after") or {}
    if b:
        pdf.set_font(font, "B", 10.5)
        pdf.cell(w, 6, t(bi("Balances after this payment", "សមតុល្យក្រោយការបង់")), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(font, "", 9.5)
        for en, km, key in (("Outstanding principal", "ប្រាក់ដើមនៅសល់", "principal_outstanding"),
                            ("Interest due", "ការប្រាក់ត្រូវបង់", "interest_due"),
                            ("Amount overdue", "ទឹកប្រាក់ហួសកំណត់", "amount_overdue"),
                            ("Unapplied credit", "ប្រាក់មិនទាន់កាត់កង", "unapplied")):
            pdf.cell(80, 6, t(bi(en, km)))
            pdf.cell(w - 80, 6, f"{money(b.get(key, '0'), cur)} {cur}", align="R", new_x="LMARGIN", new_y="NEXT")
        nxt = b.get("next_installment")
        if nxt:
            pdf.cell(80, 6, t(bi("Next installment", "វគ្គបន្ទាប់")))
            pdf.cell(w - 80, 6, f"#{nxt['no']} · {dmy(nxt['due_date'])} · {money(nxt['amount'], cur)} {cur}", align="R",
                     new_x="LMARGIN", new_y="NEXT")
    pdf.ln(14)
    col = w / 2
    y = pdf.get_y()
    for i, s in enumerate((bi("Received by", "អ្នកទទួល") + f": {data['cashier']}", bi("Payer", "អ្នកបង់"))):
        x = pdf.l_margin + i * col
        pdf.line(x + 4, y + 10, x + col - 8, y + 10)
        pdf.set_xy(x + 4, y + 11)
        pdf.cell(col - 12, 5, t(s))
    pdf.ln(14)
    pdf.set_font(font, "", 7.5)
    pdf.multi_cell(w, 4, t(f"{data['receipt_no']} · printed {data['printed_at']} · print #{data['print_no']}"),
                   new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
