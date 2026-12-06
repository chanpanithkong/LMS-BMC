"""Bank reconciliation from imported statements (FR-ACC-010, AT-ACC-107). Phase 8.

A statement (CSV) is imported for one bank account of the chart; its lines must run from the opening to the closing
balance. Each line is matched to general-ledger lines on that account (automatically: same amount, value date within
MATCH_DAYS, one candidate; or by hand: one or more GL lines that add up to the line). Items only the bank has recorded
(charges, interest) get an adjustment journal that goes through manual-journal approval; once posted it clears the line.

    difference = (closing balance - statement lines not yet booked) - (GL balance at period end - GL items not yet cleared)
A statement is reconciled when every line is cleared and the difference is zero.
"""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.accounting import GLAccount, JournalEntry, JournalLine
from app.models.finance import BankMatch, BankStatement, BankStatementLine
from app.services.posting import q2

ZERO = Decimal("0.00")
MATCH_DAYS = 3
LIVE = ("POSTED", "REVERSED")
CLEARED = ("MATCHED", "ADJUSTED")


def _now():
    return datetime.now(timezone.utc)


def _date(v: str) -> date:
    v = (v or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(v)


def _money(v: str) -> Decimal:
    v = (v or "").strip().replace(",", "").replace("$", "").replace("៛", "")
    if v.startswith("(") and v.endswith(")"):
        v = "-" + v[1:-1]
    return q2(Decimal(v)) if v else ZERO


ALIASES = {"date": ("date", "txn_date", "transaction date", "value date", "posting date"),
           "description": ("description", "details", "narrative", "particulars", "memo"),
           "reference": ("reference", "ref", "cheque", "transaction id"),
           "amount": ("amount", "net amount"),
           "money_in": ("money in", "credit", "deposit", "deposits", "in"),
           "money_out": ("money out", "debit", "withdrawal", "withdrawals", "out")}


def parse_csv(text: str) -> list[dict]:
    """Header row required: date, description, [reference], and amount (+ in / - out) or money in / money out columns."""
    text = text.lstrip("﻿")
    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise unprocessable("VALIDATION_FAILED", "The file needs a header row and at least one transaction", "ឯកសារត្រូវមានជួរចំណងជើង និងប្រតិបត្តិការ")
    head = [h.strip().lower() for h in rows[0]]
    idx = {}
    for key, names in ALIASES.items():
        for i, h in enumerate(head):
            if h in names:
                idx[key] = i
                break
    if "date" not in idx or "description" not in idx or not ("amount" in idx or "money_in" in idx or "money_out" in idx):
        raise unprocessable("VALIDATION_FAILED", "Columns needed: date, description and amount (or money in / money out)",
                            "ត្រូវការជួរឈរ៖ ថ្ងៃ ការពិពណ៌នា និងចំនួនទឹកប្រាក់")
    out, errors = [], []
    for n, r in enumerate(rows[1:], start=2):
        def g(k):
            return r[idx[k]] if k in idx and idx[k] < len(r) else ""
        try:
            d = _date(g("date"))
            amt = _money(g("amount")) if "amount" in idx else _money(g("money_in")) - _money(g("money_out"))
        except (ValueError, InvalidOperation):
            errors.append({"field": f"row {n}", "code": "INVALID_VALUE"})
            continue
        if amt == 0:
            continue
        out.append({"txn_date": d, "description": (g("description") or "-").strip()[:300], "reference": (g("reference") or "").strip()[:80] or None,
                    "amount": amt})
    if errors:
        raise unprocessable("VALIDATION_FAILED", f"{len(errors)} row(s) have an invalid date or amount", "ជួរខ្លះមានថ្ងៃ ឬចំនួនមិនត្រឹមត្រូវ", errors[:20])
    return out


async def check_account(db: AsyncSession, code: str) -> GLAccount:
    a = (await db.execute(select(GLAccount).where(GLAccount.code == code))).scalar_one_or_none()
    if a is None or a.account_type != "ASSET" or not a.postable:
        raise unprocessable("VALIDATION_FAILED", "Choose a postable asset account for the bank", "សូមជ្រើសគណនីទ្រព្យសកម្មសម្រាប់ធនាគារ")
    return a


async def validate_new(db: AsyncSession, code: str, currency: str, period_from: date, period_to: date, opening: Decimal,
                       closing: Decimal, lines: list[dict]) -> None:
    await check_account(db, code)
    if period_from > period_to:
        raise unprocessable("VALIDATION_FAILED", "The statement starts after it ends", "ថ្ងៃចាប់ផ្តើមក្រោយថ្ងៃបញ្ចប់")
    if period_to > date.today():
        raise unprocessable("VALIDATION_FAILED", "The statement period cannot end in the future", "មិនអាចបញ្ចប់នៅថ្ងៃអនាគត")
    bad = [l for l in lines if l["txn_date"] < period_from or l["txn_date"] > period_to]
    if bad:
        raise unprocessable("VALIDATION_FAILED", f"{len(bad)} line(s) fall outside the statement period", "ប្រតិបត្តិការខ្លះនៅក្រៅរយៈពេល")
    total = q2(sum((l["amount"] for l in lines), ZERO))
    if q2(opening + total) != q2(closing):
        raise unprocessable("STATEMENT_UNBALANCED", f"Opening {opening} + lines {total} = {q2(opening + total)}, not the closing balance {closing}",
                            "សមតុល្យដើម បូកប្រតិបត្តិការ មិនស្មើសមតុល្យចុងគ្រា")
    clash = (await db.execute(select(BankStatement).where(BankStatement.account_code == code, BankStatement.currency == currency,
                                                          BankStatement.period_from <= period_to,
                                                          BankStatement.period_to >= period_from))).scalars().first()
    if clash:
        raise conflict("STATEMENT_OVERLAP", f"Statement {clash.number} already covers part of this period", "របាយការណ៍មួយទៀតគ្របដណ្តប់រយៈពេលនេះ")


def _signed(jl: JournalLine) -> Decimal:
    return q2(jl.debit - jl.credit)  # bank accounts are assets: money in is a debit


async def gl_lines(db: AsyncSession, st: BankStatement, date_from: date, date_to: date, only_open: bool = True) -> list[tuple]:
    """(JournalLine, JournalEntry) on the statement's account and currency, entry date in the window."""
    stmt = (select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
            .where(JournalLine.account_code == st.account_code, JournalEntry.currency == st.currency, JournalEntry.status.in_(LIVE),
                   JournalEntry.entry_date >= date_from, JournalEntry.entry_date <= date_to))
    if only_open:
        stmt = stmt.outerjoin(BankMatch, BankMatch.journal_line_id == JournalLine.id).where(BankMatch.id.is_(None))
    return list((await db.execute(stmt.order_by(JournalEntry.entry_date, JournalEntry.number, JournalLine.line_no))).all())


async def refresh_adjustments(db: AsyncSession, st: BankStatement) -> None:
    """Adjustment journals: posted -> the line is cleared by its bank-account line; rejected -> the line is open again."""
    for l in st.lines:
        if l.status != "ADJUSTMENT_PENDING" or not l.adjustment_journal_id:
            continue
        j = (await db.execute(select(JournalEntry).where(JournalEntry.id == l.adjustment_journal_id))).scalar_one_or_none()
        if j is None or j.status == "REJECTED":
            l.status, l.adjustment_journal_id, l.note = "UNMATCHED", None, "Adjustment journal rejected"
        elif j.status in LIVE:
            jl = (await db.execute(select(JournalLine).where(JournalLine.journal_id == j.id, JournalLine.account_code == st.account_code))).scalars().first()
            if jl is not None and not (await db.execute(select(BankMatch).where(BankMatch.journal_line_id == jl.id))).scalar_one_or_none():
                db.add(BankMatch(statement_line_id=l.id, journal_line_id=jl.id))
            l.status, l.match_method = "ADJUSTED", "MANUAL"
    await db.flush()


async def auto_match(db: AsyncSession, st: BankStatement, user_id) -> int:
    """One candidate with the same amount within MATCH_DAYS (a reference found in the journal breaks ties)."""
    window = await gl_lines(db, st, st.period_from - timedelta(days=MATCH_DAYS), st.period_to + timedelta(days=MATCH_DAYS))
    taken: set = set()
    n = 0
    for l in st.lines:
        if l.status != "UNMATCHED":
            continue
        cands = [(jl, je) for jl, je in window if jl.id not in taken and _signed(jl) == q2(l.amount)
                 and abs((je.value_date - l.txn_date).days) <= MATCH_DAYS]
        if len(cands) > 1 and l.reference:
            ref = l.reference.lower()
            narrowed = [(jl, je) for jl, je in cands if ref in (je.description or "").lower() or ref in je.number.lower()
                        or ref in (jl.memo or "").lower()]
            if narrowed:
                cands = narrowed
        if len(cands) > 1:  # still ambiguous: the closest date, if only one is closest
            best = min(abs((je.value_date - l.txn_date).days) for _, je in cands)
            cands = [(jl, je) for jl, je in cands if abs((je.value_date - l.txn_date).days) == best]
        if len(cands) != 1:
            continue
        jl, _ = cands[0]
        taken.add(jl.id)
        db.add(BankMatch(statement_line_id=l.id, journal_line_id=jl.id))
        l.status, l.match_method, l.matched_by, l.matched_at = "MATCHED", "AUTO", user_id, _now()
        n += 1
    await db.flush()
    return n


async def manual_match(db: AsyncSession, st: BankStatement, line: BankStatementLine, journal_line_ids: list, user_id) -> None:
    if line.status != "UNMATCHED":
        raise conflict("INVALID_STATE", f"The line is {line.status.lower().replace('_', ' ')}", "ជួរនេះមិនទាន់អាចផ្គូផ្គងបាន")
    ids = set(journal_line_ids)
    rows = [(jl, je) for jl, je in await gl_lines(db, st, date(1900, 1, 1), st.period_to + timedelta(days=31)) if jl.id in ids]
    if len(rows) != len(ids):
        raise conflict("INVALID_STATE", "Some ledger lines are not on this account or are already cleared", "ជួរខ្លះមិនត្រឹមត្រូវ ឬបានផ្គូផ្គងរួច")
    total = q2(sum((_signed(jl) for jl, _ in rows), ZERO))
    if total != q2(line.amount):
        raise unprocessable("MATCH_AMOUNT_MISMATCH", f"The ledger lines add up to {total}, the statement line is {q2(line.amount)}",
                            "ចំនួនមិនស្មើគ្នា")
    for jl, _ in rows:
        db.add(BankMatch(statement_line_id=line.id, journal_line_id=jl.id))
    line.status, line.match_method, line.matched_by, line.matched_at = "MATCHED", "MANUAL", user_id, _now()
    await db.flush()


async def unmatch(db: AsyncSession, line: BankStatementLine) -> None:
    if line.status != "MATCHED":
        raise conflict("INVALID_STATE", "Only matched lines can be unmatched", "មានតែជួរដែលបានផ្គូផ្គងទេដែលអាចដកវិញបាន")
    for m in (await db.execute(select(BankMatch).where(BankMatch.statement_line_id == line.id))).scalars().all():
        await db.delete(m)
    line.status, line.match_method, line.matched_by, line.matched_at = "UNMATCHED", None, None, None
    await db.flush()


async def summary(db: AsyncSession, st: BankStatement) -> dict:
    first = (await db.execute(select(func.min(BankStatement.period_from)).where(BankStatement.account_code == st.account_code,
                                                                                BankStatement.currency == st.currency))).scalar_one()
    book = (await db.execute(select(func.coalesce(func.sum(JournalLine.debit), 0) - func.coalesce(func.sum(JournalLine.credit), 0))
                             .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                             .where(JournalLine.account_code == st.account_code, JournalEntry.currency == st.currency,
                                    JournalEntry.status.in_(LIVE), JournalEntry.entry_date <= st.period_to))).scalar_one()
    book = q2(book or 0)
    uncleared = await gl_lines(db, st, first or st.period_from, st.period_to)
    outstanding = q2(sum((_signed(jl) for jl, _ in uncleared), ZERO))
    open_lines = [l for l in st.lines if l.status not in CLEARED]
    unbooked = q2(sum((l.amount for l in open_lines), ZERO))
    adj_bank = q2(st.closing_balance - unbooked)
    adj_book = q2(book - outstanding)
    return {"gl_balance": str(book), "uncleared_gl_items": len(uncleared), "uncleared_gl_total": str(outstanding),
            "open_statement_lines": len(open_lines), "open_statement_total": str(unbooked), "adjusted_bank": str(adj_bank),
            "adjusted_book": str(adj_book), "difference": str(q2(adj_bank - adj_book)),
            "matched": sum(1 for l in st.lines if l.status in CLEARED), "lines": len(st.lines),
            "can_complete": st.status == "OPEN" and not open_lines and adj_bank == adj_book}
