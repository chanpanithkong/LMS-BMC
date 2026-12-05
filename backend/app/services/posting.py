"""Posting service (§12.3): balanced journals inside the business transaction (BR-ACC-001).

Lines name either a posting role (resolved through account mappings, FR-ACC-002) or an account code.
A missing mapping, an unknown or non-postable account, or an unbalanced journal raises before anything is committed,
so the calling loan event rolls back with it (AT-ACC-01).
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, conflict, unprocessable
from app.models.accounting import AccountingPeriod, AccountMapping, GLAccount, JournalEntry, JournalLine
from app.services.common import next_document_number

CENT = Decimal("0.01")
ZERO = Decimal("0")


def q2(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Line:
    key: Optional[str] = None      # posting role, e.g. "LOAN_PRINCIPAL"
    code: Optional[str] = None     # explicit account code (manual journals)
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    memo: Optional[str] = None


def dr(key: str, amount, memo: Optional[str] = None) -> Line:
    return Line(key=key, debit=q2(amount), memo=memo)


def cr(key: str, amount, memo: Optional[str] = None) -> Line:
    return Line(key=key, credit=q2(amount), memo=memo)


def mapping_missing(key: str) -> AppException:
    return unprocessable("ACCOUNT_MAPPING_MISSING", f"No account is mapped for {key}; ask the accountant to add the mapping",
                         f"មិនទាន់កំណត់គណនីសម្រាប់ {key}", [{"field": "mapping", "code": key}])


async def resolve_account(db: AsyncSession, key: str, product_id: Optional[uuid.UUID] = None,
                          branch_id: Optional[uuid.UUID] = None) -> str:
    rows = (await db.execute(select(AccountMapping).where(AccountMapping.key == key))).scalars().all()

    def score(m: AccountMapping) -> int:
        if m.product_id and m.product_id != product_id:
            return -1
        if m.branch_id and m.branch_id != branch_id:
            return -1
        return (2 if m.product_id else 0) + (1 if m.branch_id else 0)

    best = max(rows, key=score, default=None)
    if best is None or score(best) < 0:
        raise mapping_missing(key)
    return best.account_code


def _period_bounds(d: date) -> tuple[str, date, date]:
    return f"{d.year:04d}-{d.month:02d}", d.replace(day=1), d.replace(day=monthrange(d.year, d.month)[1])


async def get_period(db: AsyncSession, d: date) -> AccountingPeriod:
    code, start, end = _period_bounds(d)
    p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.code == code))).scalar_one_or_none()
    if p is None:
        p = AccountingPeriod(code=code, start_date=start, end_date=end, status="OPEN")
        db.add(p)
        await db.flush()
    return p


async def accounting_date(db: AsyncSession, value_date: date, *, strict: bool = False) -> tuple[date, str]:
    """§12.3: the value date if its period is open, otherwise the first day of the next open period."""
    p = await get_period(db, value_date)
    if p.status == "OPEN":
        return value_date, p.code
    if strict:
        raise conflict("PERIOD_CLOSED", f"Accounting period {p.code} is closed", f"គ្រាគណនេយ្យ {p.code} បានបិទ")
    d = p.end_date
    for _ in range(36):
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        p = await get_period(db, nxt)
        if p.status == "OPEN":
            return p.start_date, p.code
        d = p.end_date
    raise conflict("PERIOD_CLOSED", "No open accounting period", "គ្មានគ្រាគណនេយ្យបើក")


async def _check_accounts(db: AsyncSession, codes: Iterable[str]) -> None:
    codes = set(codes)
    found = {a.code: a for a in (await db.execute(select(GLAccount).where(GLAccount.code.in_(codes)))).scalars().all()}
    for c in codes:
        a = found.get(c)
        if a is None:
            raise unprocessable("ACCOUNT_NOT_FOUND", f"Account {c} does not exist", f"គណនី {c} មិនមាន")
        if not a.postable or not a.is_active:
            raise unprocessable("ACCOUNT_NOT_POSTABLE", f"Account {c} does not accept postings", f"គណនី {c} មិនអាចកត់ត្រាបាន")


def check_balanced(lines: list[Line]) -> tuple[Decimal, Decimal]:
    d = sum((q2(l.debit) for l in lines), ZERO)
    c = sum((q2(l.credit) for l in lines), ZERO)
    if d != c or d == ZERO:
        raise unprocessable("UNBALANCED_JOURNAL", f"Debits {d} do not equal credits {c}", f"ឥណពន្ធ {d} មិនស្មើឥណទាន {c}",
                            [{"field": "lines", "code": "UNBALANCED_JOURNAL"}])
    for l in lines:
        if l.debit < 0 or l.credit < 0 or (l.debit and l.credit):
            raise unprocessable("VALIDATION_FAILED", "Each line is either a debit or a credit, never negative",
                                "បន្ទាត់នីមួយៗត្រូវជាឥណពន្ធ ឬឥណទាន")
    return d, c


async def post_journal(db: AsyncSession, *, user_id: Optional[uuid.UUID], value_date: date, currency: str,
                       source_type: str, description: str, lines: list[Line], source_id: Optional[uuid.UUID] = None,
                       loan_id: Optional[uuid.UUID] = None, branch_id: Optional[uuid.UUID] = None,
                       product_id: Optional[uuid.UUID] = None, manual: bool = False,
                       status: str = "POSTED") -> Optional[JournalEntry]:
    """Build and add a journal. Zero lines are dropped; a journal with nothing left is skipped (returns None)."""
    lines = [l for l in lines if q2(l.debit) or q2(l.credit)]
    if not lines:
        return None
    check_balanced(lines)
    resolved: list[tuple[str, Line]] = []
    for l in lines:
        code = l.code or await resolve_account(db, l.key, product_id, branch_id)  # type: ignore[arg-type]
        resolved.append((code, l))
    await _check_accounts(db, [c for c, _ in resolved])
    entry, period = await accounting_date(db, value_date, strict=manual)
    total = sum((q2(l.debit) for _, l in resolved), ZERO)
    j = JournalEntry(number=await next_document_number(db, "JOURNAL", "JE"), entry_date=entry, value_date=value_date,
                     period_code=period, currency=currency, branch_id=branch_id, source_type=source_type, source_id=source_id,
                     loan_id=loan_id, description=description[:2000], manual=manual, status=status, total=total,
                     created_by=user_id)
    j.lines = [JournalLine(line_no=i + 1, account_code=c, debit=q2(l.debit), credit=q2(l.credit), memo=(l.memo or None))
               for i, (c, l) in enumerate(resolved)]
    db.add(j)
    await db.flush()
    return j


async def reverse_journal(db: AsyncSession, journal_id: Optional[uuid.UUID], *, user_id: Optional[uuid.UUID], reason: str,
                          value_date: Optional[date] = None, source_type: Optional[str] = None) -> Optional[JournalEntry]:
    """BR-ACC-004: exact mirror of a posted journal; the original stays and is marked REVERSED."""
    if journal_id is None:
        return None
    orig = (await db.execute(select(JournalEntry).where(JournalEntry.id == journal_id))).scalar_one_or_none()
    if orig is None:
        return None
    if orig.status != "POSTED" or orig.reversed_by_id:
        raise conflict("ALREADY_REVERSED", f"Journal {orig.number} is already reversed", f"ទិន្នានុប្បវត្តិ {orig.number} បានបង្វិលរួច")
    await db.refresh(orig, attribute_names=["lines"])
    vd = value_date or orig.value_date
    entry, period = await accounting_date(db, vd)
    rev = JournalEntry(number=await next_document_number(db, "JOURNAL", "JE"), entry_date=entry, value_date=vd,
                       period_code=period, currency=orig.currency, branch_id=orig.branch_id,
                       source_type=source_type or orig.source_type, source_id=orig.source_id, loan_id=orig.loan_id,
                       description=f"Reversal of {orig.number}: {reason}"[:2000], manual=orig.manual, status="POSTED",
                       total=orig.total, reversal_of_id=orig.id, created_by=user_id)
    rev.lines = [JournalLine(line_no=l.line_no, account_code=l.account_code, debit=l.credit, credit=l.debit, memo=l.memo)
                 for l in orig.lines]
    db.add(rev)
    await db.flush()
    orig.status, orig.reversed_by_id = "REVERSED", rev.id
    return rev


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
