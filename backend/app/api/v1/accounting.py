"""ACC (§6.18, PG-23): chart of accounts, mappings, journals (automatic and manual with maker-checker), trial balance,
account ledger, periods with close checks, subledger reconciliation, end of day and journal export."""
import csv
import io
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.hardening import export_limit
from app.core.deps import CurrentUser, get_client_ip, require_permission
from app.core.exceptions import conflict, not_found, unprocessable
from app.models.accounting import (
    ACCOUNT_TYPES, DEBIT_NORMAL, MAPPING_KEYS, AccountingPeriod, AccountMapping, GLAccount, JournalEntry, JournalLine,
)
from app.models.auth import Branch, User
from app.models.ledger import EodRun
from app.models.products import LoanProduct
from app.schemas.common import ok
from app.services import eod as eod_svc
from app.services import servicing as svc
from app.services.common import assert_not_self_approval, record_audit_log
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import Line, get_period, post_journal, q2, reverse_journal

router = APIRouter(prefix="/accounting", tags=["Accounting"])
ZERO = Decimal("0.00")


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


def _signed(acct_type: Optional[str], d: Decimal, c: Decimal) -> Decimal:
    return q2(d - c) if (acct_type or "ASSET") in DEBIT_NORMAL else q2(c - d)


LIVE = ("POSTED", "REVERSED")  # a reversed journal stays in the books; its mirror offsets it


# ============================================================================ chart of accounts (FR-ACC-001)
class AccountIn(BaseModel):
    code: str = Field(..., min_length=3, max_length=20, pattern=r"^[0-9A-Za-z.\-]+$")
    name_en: str = Field(..., min_length=2, max_length=160)
    name_km: Optional[str] = Field(None, max_length=160)
    account_type: Literal["ASSET", "CONTRA_ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE", "MEMO"]
    parent_code: Optional[str] = Field(None, max_length=20)
    currency: Optional[Literal["USD", "KHR"]] = None
    postable: bool = True


class AccountPatch(BaseModel):
    name_en: Optional[str] = Field(None, min_length=2, max_length=160)
    name_km: Optional[str] = Field(None, max_length=160)
    parent_code: Optional[str] = Field(None, max_length=20)
    postable: Optional[bool] = None
    is_active: Optional[bool] = None


async def _account_balances(db, as_of: Optional[date] = None, currency: Optional[str] = None,
                             branch_id: Optional[uuid.UUID] = None) -> dict:
    stmt = select(JournalLine.account_code, JournalEntry.currency, func.sum(JournalLine.debit), func.sum(JournalLine.credit)) \
        .join(JournalEntry, JournalEntry.id == JournalLine.journal_id).where(JournalEntry.status.in_(LIVE))
    if as_of:
        stmt = stmt.where(JournalEntry.entry_date <= as_of)
    if currency:
        stmt = stmt.where(JournalEntry.currency == currency)
    if branch_id:
        stmt = stmt.where(JournalEntry.branch_id == branch_id)
    out: dict = defaultdict(dict)
    for code, cur, d, c in (await db.execute(stmt.group_by(JournalLine.account_code, JournalEntry.currency))).all():
        out[code][cur] = (q2(d or 0), q2(c or 0))
    return out


def _acct(a: GLAccount, bal: dict, used: bool) -> dict:
    return {"id": str(a.id), "code": a.code, "name_en": a.name_en, "name_km": a.name_km, "account_type": a.account_type,
            "parent_code": a.parent_code, "currency": a.currency, "postable": a.postable, "is_active": a.is_active, "used": used,
            "balances": {cur: str(_signed(a.account_type, d, c)) for cur, (d, c) in bal.items()}}


@router.get("/accounts")
async def list_accounts(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    accts = (await db.execute(select(GLAccount).order_by(GLAccount.code))).scalars().all()
    bals = await _account_balances(db)
    return ok([_acct(a, bals.get(a.code, {}), a.code in bals) for a in accts])


@router.post("/accounts", status_code=201)
async def create_account(payload: AccountIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("accounting", "create")),
                         db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(GLAccount).where(GLAccount.code == payload.code))).scalar_one_or_none():
        raise conflict("DUPLICATE_CODE", f"Account {payload.code} already exists", f"គណនី {payload.code} មានរួចហើយ")
    a = GLAccount(**payload.model_dump(), created_by=current_user.id)
    db.add(a)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "GLAccount", a.id, None, payload.model_dump())
    await db.commit()
    return ok(_acct(a, {}, False))


@router.patch("/accounts/{code}")
async def update_account(code: str, payload: AccountPatch, request: Request,
                         current_user: CurrentUser = Depends(require_permission("accounting", "update")),
                         db: AsyncSession = Depends(get_db)):
    a = (await db.execute(select(GLAccount).where(GLAccount.code == code))).scalar_one_or_none()
    if not a:
        raise not_found("Account")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("is_active") is False or changes.get("postable") is False:
        mapped = (await db.execute(select(AccountMapping).where(AccountMapping.account_code == code))).scalars().first()
        if mapped:
            raise conflict("ACCOUNT_IN_USE", f"Account {code} is mapped to {mapped.key}; change the mapping first",
                           "គណនីនេះកំពុងប្រើក្នុងការកំណត់")
    old = {k: getattr(a, k) for k in changes}
    for k, v in changes.items():
        setattr(a, k, v)
    await _audit(db, request, current_user, "UPDATE", "GLAccount", a.id, old, changes)
    await db.commit()
    bals = await _account_balances(db)
    return ok(_acct(a, bals.get(a.code, {}), a.code in bals))


@router.get("/accounts/{code}/ledger")
async def account_ledger(code: str, date_from: Optional[date] = None, date_to: Optional[date] = None, currency: Optional[str] = None,
                         current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    a = (await db.execute(select(GLAccount).where(GLAccount.code == code))).scalar_one_or_none()
    if not a:
        raise not_found("Account")
    stmt = select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.journal_id) \
        .where(JournalLine.account_code == code, JournalEntry.status.in_(LIVE))
    if currency:
        stmt = stmt.where(JournalEntry.currency == currency)
    opening: dict = defaultdict(lambda: ZERO)
    if date_from:
        for l, j in (await db.execute(stmt.where(JournalEntry.entry_date < date_from))).all():
            opening[j.currency] += _signed(a.account_type, l.debit, l.credit)
        stmt = stmt.where(JournalEntry.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(JournalEntry.entry_date <= date_to)
    rows = (await db.execute(stmt.order_by(JournalEntry.entry_date, JournalEntry.number).limit(2000))).all()
    running = dict(opening)
    out = []
    for l, j in rows:
        running[j.currency] = q2(running.get(j.currency, ZERO) + _signed(a.account_type, l.debit, l.credit))
        out.append({"journal_id": str(j.id), "number": j.number, "entry_date": j.entry_date.isoformat(), "currency": j.currency,
                    "description": j.description, "source_type": j.source_type, "debit": str(l.debit), "credit": str(l.credit),
                    "memo": l.memo, "balance": str(running[j.currency])})
    return ok({"account": _acct(a, {}, True), "opening": {k: str(v) for k, v in opening.items()}, "lines": out})


# ============================================================================ mappings (FR-ACC-002)
class MappingIn(BaseModel):
    key: str
    account_code: str
    product_id: Optional[uuid.UUID] = None
    branch_id: Optional[uuid.UUID] = None


@router.get("/mappings")
async def list_mappings(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(AccountMapping).order_by(AccountMapping.key))).scalars().all()
    prods = {p.id: p.code for p in (await db.execute(select(LoanProduct))).scalars().all()}
    brs = {b.id: b.code for b in (await db.execute(select(Branch))).scalars().all()}
    return ok({"keys": [{"key": k, "description": v} for k, v in MAPPING_KEYS.items()],
               "mappings": [{"id": str(m.id), "key": m.key, "account_code": m.account_code,
                             "product_id": str(m.product_id) if m.product_id else None, "product_code": prods.get(m.product_id),
                             "branch_id": str(m.branch_id) if m.branch_id else None, "branch_code": brs.get(m.branch_id)}
                            for m in rows]})


@router.put("/mappings")
async def upsert_mapping(payload: MappingIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("accounting", "update")),
                         db: AsyncSession = Depends(get_db)):
    if payload.key not in MAPPING_KEYS:
        raise unprocessable("VALIDATION_FAILED", f"Unknown posting role {payload.key}", "តួនាទីមិនស្គាល់")
    a = (await db.execute(select(GLAccount).where(GLAccount.code == payload.account_code))).scalar_one_or_none()
    if not a or not a.postable or not a.is_active:
        raise unprocessable("ACCOUNT_NOT_POSTABLE", f"Account {payload.account_code} is missing or not postable", "គណនីមិនអាចកត់ត្រាបាន")
    m = (await db.execute(select(AccountMapping).where(AccountMapping.key == payload.key, AccountMapping.product_id.is_(payload.product_id)
                                                       if payload.product_id is None else AccountMapping.product_id == payload.product_id,
                                                       AccountMapping.branch_id.is_(None) if payload.branch_id is None
                                                       else AccountMapping.branch_id == payload.branch_id))).scalar_one_or_none()
    old = m.account_code if m else None
    if m is None:
        m = AccountMapping(**payload.model_dump(), created_by=current_user.id)
        db.add(m)
    else:
        m.account_code = payload.account_code
    await db.flush()
    await _audit(db, request, current_user, "MAP", "AccountMapping", m.id, {"account_code": old}, payload.model_dump(mode="json"))
    await db.commit()
    return ok({"id": str(m.id), "key": m.key, "account_code": m.account_code})


@router.delete("/mappings/{mid}")
async def delete_mapping(mid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "update")),
                         db: AsyncSession = Depends(get_db)):
    m = (await db.execute(select(AccountMapping).where(AccountMapping.id == mid))).scalar_one_or_none()
    if not m:
        raise not_found("Mapping")
    await _audit(db, request, current_user, "UNMAP", "AccountMapping", m.id, {"key": m.key, "account_code": m.account_code}, None)
    await db.delete(m)
    await db.commit()
    return ok({"removed": True})


# ============================================================================ journals (FR-ACC-003..005, FR-ACC-009)
def _jout(j: JournalEntry, names: dict, user: Optional[CurrentUser] = None, lines: bool = True) -> dict:
    acts = []
    if user and j.manual and j.status == "PENDING_APPROVAL" and user.has_permission("accounting", "approve") and j.created_by != user.id:
        acts += ["approve", "reject"]
    if user and j.status == "POSTED" and j.manual and not j.reversal_of_id and user.has_permission("accounting", "create"):
        acts.append("reverse")
    out = {"id": str(j.id), "number": j.number, "entry_date": j.entry_date.isoformat(), "value_date": j.value_date.isoformat(),
           "period_code": j.period_code, "currency": j.currency, "source_type": j.source_type,
           "source_id": str(j.source_id) if j.source_id else None, "loan_id": str(j.loan_id) if j.loan_id else None,
           "description": j.description, "manual": j.manual, "status": j.status, "total": str(j.total),
           "created_by": names.get(j.created_by), "created_at": j.created_at.isoformat(), "approved_by": names.get(j.approved_by),
           "decision_reason": j.decision_reason, "reversal_of_id": str(j.reversal_of_id) if j.reversal_of_id else None,
           "reversed_by_id": str(j.reversed_by_id) if j.reversed_by_id else None, "actions": acts}
    if lines:
        out["lines"] = [{"line_no": l.line_no, "account_code": l.account_code, "debit": str(l.debit), "credit": str(l.credit),
                         "memo": l.memo} for l in j.lines]
    return out


@router.get("/journals")
async def list_journals(q: Optional[str] = None, status: Optional[str] = None, source_type: Optional[str] = None,
                        manual: Optional[bool] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
                        account_code: Optional[str] = None, page: int = 1, page_size: int = 25,
                        current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(JournalEntry).options(selectinload(JournalEntry.lines))
    if status:
        stmt = stmt.where(JournalEntry.status.in_(status.split(",")))
    if source_type:
        stmt = stmt.where(JournalEntry.source_type.in_(source_type.split(",")))
    if manual is not None:
        stmt = stmt.where(JournalEntry.manual.is_(manual))
    if date_from:
        stmt = stmt.where(JournalEntry.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(JournalEntry.entry_date <= date_to)
    if account_code:
        stmt = stmt.where(JournalEntry.id.in_(select(JournalLine.journal_id).where(JournalLine.account_code == account_code)))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(JournalEntry.number.ilike(like), JournalEntry.description.ilike(like)))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    rows = (await db.execute(stmt.order_by(JournalEntry.created_at.desc(), JournalEntry.number.desc())
                             .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    names = await _names(db)
    return ok([_jout(j, names, current_user) for j in rows], page=page, page_size=page_size, total=total)


@router.get("/journals/export", dependencies=[Depends(export_limit)])
async def export_journals(date_from: date, date_to: date, request: Request,
                          current_user: CurrentUser = Depends(require_permission("accounting", "export")),
                          db: AsyncSession = Depends(get_db)):
    """FR-ACC-014: balanced journal lines for an external accounting system (CSV)."""
    rows = (await db.execute(select(JournalEntry, JournalLine).join(JournalLine, JournalLine.journal_id == JournalEntry.id)
                             .where(JournalEntry.status.in_(LIVE), JournalEntry.entry_date >= date_from, JournalEntry.entry_date <= date_to)
                             .order_by(JournalEntry.entry_date, JournalEntry.number, JournalLine.line_no))).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["journal_no", "entry_date", "value_date", "currency", "source_type", "description", "line", "account", "debit", "credit", "memo"])
    for j, l in rows:
        w.writerow([j.number, j.entry_date.isoformat(), j.value_date.isoformat(), j.currency, j.source_type, j.description,
                    l.line_no, l.account_code, str(l.debit), str(l.credit), l.memo or ""])
    await _audit(db, request, current_user, "EXPORT", "JournalEntry", "export", None,
                 {"from": date_from.isoformat(), "to": date_to.isoformat(), "lines": len(rows)})
    await db.commit()
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="journals_{date_from}_{date_to}.csv"'})


@router.get("/journals/{jid}")
async def get_journal(jid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("accounting", "view")),
                      db: AsyncSession = Depends(get_db)):
    j = (await db.execute(select(JournalEntry).where(JournalEntry.id == jid).options(selectinload(JournalEntry.lines)))).scalar_one_or_none()
    if not j:
        raise not_found("Journal")
    return ok(_jout(j, await _names(db), current_user))


class LineIn(BaseModel):
    account_code: str = Field(..., max_length=20)
    debit: Decimal = Field(Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    credit: Decimal = Field(Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    memo: Optional[str] = Field(None, max_length=300)


class ManualJournalIn(BaseModel):
    entry_date: date
    currency: Literal["USD", "KHR"]
    branch_id: Optional[uuid.UUID] = None
    description: str = Field(..., min_length=3, max_length=1000)
    lines: list[LineIn] = Field(..., min_length=2, max_length=100)


@router.post("/journals", status_code=201)
async def create_manual_journal(payload: ManualJournalIn, request: Request,
                                current_user: CurrentUser = Depends(require_permission("accounting", "create")),
                                db: AsyncSession = Depends(get_db)):
    """FR-ACC-009: prepared by one user, posted only after approval by another (AT-ACC-02: unbalanced is rejected)."""
    body = payload.model_dump(mode="json")
    stored = await idem_lookup(db, request, current_user, "journal.create", body)
    if stored is not None:
        return stored
    j = await post_journal(db, user_id=current_user.id, value_date=payload.entry_date, currency=payload.currency,
                           source_type="MANUAL", description=payload.description, branch_id=payload.branch_id, manual=True,
                           status="PENDING_APPROVAL",
                           lines=[Line(code=l.account_code, debit=l.debit, credit=l.credit, memo=l.memo) for l in payload.lines])
    if j is None:
        raise unprocessable("UNBALANCED_JOURNAL", "The journal has no amounts", "ទិន្នានុប្បវត្តិគ្មានទឹកប្រាក់")
    await _audit(db, request, current_user, "CREATE", "JournalEntry", j.id, None, {"number": j.number, "total": str(j.total)})
    await db.refresh(j, attribute_names=["lines"])
    resp = ok(_jout(j, await _names(db), current_user))
    await idem_save(db, request, current_user, "journal.create", body, resp)
    await db.commit()
    return resp


class DecisionIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


async def _journal(db, jid: uuid.UUID) -> JournalEntry:
    j = (await db.execute(select(JournalEntry).where(JournalEntry.id == jid).options(selectinload(JournalEntry.lines)))).scalar_one_or_none()
    if not j:
        raise not_found("Journal")
    return j


@router.post("/journals/{jid}/approve")
async def approve_journal(jid: uuid.UUID, payload: DecisionIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("accounting", "approve")),
                          db: AsyncSession = Depends(get_db)):
    j = await _journal(db, jid)
    if not j.manual or j.status != "PENDING_APPROVAL":
        raise conflict("INVALID_STATE", "Only manual journals waiting for approval can be approved", "មានតែទិន្នានុប្បវត្តិដែលរង់ចាំទើបអនុម័តបាន")
    assert_not_self_approval(j.created_by, current_user.id)
    if (await get_period(db, j.entry_date)).status != "OPEN":
        raise conflict("PERIOD_CLOSED", f"Accounting period {j.period_code} is closed", f"គ្រាគណនេយ្យ {j.period_code} បានបិទ")
    j.status, j.approved_by, j.approved_at, j.decision_reason = "POSTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "APPROVE", "JournalEntry", j.id, {"status": "PENDING_APPROVAL"}, {"status": "POSTED"}, payload.reason)
    await db.commit()
    return ok(_jout(j, await _names(db), current_user))


@router.post("/journals/{jid}/reject")
async def reject_journal(jid: uuid.UUID, payload: ReasonIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("accounting", "approve")),
                         db: AsyncSession = Depends(get_db)):
    j = await _journal(db, jid)
    if not j.manual or j.status != "PENDING_APPROVAL":
        raise conflict("INVALID_STATE", "Only manual journals waiting for approval can be rejected", "មិនអាចបដិសេធបាន")
    assert_not_self_approval(j.created_by, current_user.id)
    j.status, j.approved_by, j.approved_at, j.decision_reason = "REJECTED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "REJECT", "JournalEntry", j.id, {"status": "PENDING_APPROVAL"}, {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_jout(j, await _names(db), current_user))


@router.post("/journals/{jid}/reverse")
async def reverse_manual_journal(jid: uuid.UUID, payload: ReasonIn, request: Request,
                                 current_user: CurrentUser = Depends(require_permission("accounting", "create")),
                                 db: AsyncSession = Depends(get_db)):
    """BR-ACC-004: posted journals are corrected by a reversal journal. Loan-event journals are reversed only through
    their loan workflow (payment or disbursement reversal) so the loan ledger stays in step."""
    j = await _journal(db, jid)
    if not j.manual:
        raise conflict("INVALID_STATE", "Reverse loan postings through the payment or disbursement reversal",
                       "សូមបង្វិលតាមរយៈការបង្វិលការសង ឬការបញ្ចេញប្រាក់")
    rev = await reverse_journal(db, j.id, user_id=current_user.id, reason=payload.reason, value_date=date.today())
    await _audit(db, request, current_user, "REVERSE", "JournalEntry", j.id, {"status": "POSTED"},
                 {"status": "REVERSED", "reversal": rev.number if rev else None}, payload.reason)
    await db.commit()
    return ok(_jout(await _journal(db, rev.id), await _names(db), current_user))


# ============================================================================ trial balance (FR-ACC-011)
@router.get("/trial-balance")
async def trial_balance(as_of: Optional[date] = None, currency: str = "USD", branch_id: Optional[uuid.UUID] = None,
                        current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    accts = {a.code: a for a in (await db.execute(select(GLAccount))).scalars().all()}
    bals = await _account_balances(db, as_of or date.today(), currency, branch_id)
    rows, td, tc = [], ZERO, ZERO
    for code in sorted(bals):
        d, c = bals[code].get(currency, (ZERO, ZERO))
        net = q2(d - c)
        if not (d or c):
            continue
        a = accts.get(code)
        dr_, cr_ = (net, ZERO) if net >= 0 else (ZERO, -net)
        td, tc = td + dr_, tc + cr_
        rows.append({"code": code, "name_en": a.name_en if a else code, "name_km": a.name_km if a else None,
                     "account_type": a.account_type if a else None, "total_debit": str(d), "total_credit": str(c),
                     "debit": str(dr_), "credit": str(cr_)})
    return ok({"as_of": (as_of or date.today()).isoformat(), "currency": currency, "rows": rows, "total_debit": str(q2(td)),
               "total_credit": str(q2(tc)), "balanced": q2(td) == q2(tc)})


# ============================================================================ periods (FR-ACC-012, §12.5)
def _pout(p: AccountingPeriod, names: dict) -> dict:
    return {"id": str(p.id), "code": p.code, "start_date": p.start_date.isoformat(), "end_date": p.end_date.isoformat(), "status": p.status,
            "closed_by": names.get(p.closed_by), "closed_at": p.closed_at.isoformat() if p.closed_at else None,
            "reopened_by": names.get(p.reopened_by), "reopen_reason": p.reopen_reason}


async def _close_checks(db, p: AccountingPeriod) -> list[dict]:
    last = await eod_svc.last_completed(db)
    pending = (await db.execute(select(func.count()).select_from(JournalEntry).where(
        JournalEntry.period_code == p.code, JournalEntry.status == "PENDING_APPROVAL"))).scalar_one()
    recon = await svc.reconcile(db)
    last_txt = last.isoformat() if last else "none"
    return [
        {"code": "PERIOD_ENDED", "ok": p.end_date < date.today(), "message": "The period has ended", "message_km": "គ្រាបានបញ្ចប់"},
        {"code": "EOD_COMPLETE", "ok": bool(last and last >= p.end_date),
         "message": f"End of day completed through {p.end_date.isoformat()} (last: {last_txt})",
         "message_km": f"ការបិទថ្ងៃបានបញ្ចប់ដល់ {p.end_date.isoformat()} (ចុងក្រោយ: {last_txt})"},
        {"code": "MANUAL_JOURNALS_DECIDED", "ok": pending == 0, "message": f"{pending} manual journal(s) waiting for approval",
         "message_km": f"បញ្ជីទិនានុប្បវត្តិដោយដៃ {pending} កំពុងរង់ចាំការអនុម័ត"},
        {"code": "SUBLEDGER_RECONCILED", "ok": recon["balanced"], "message": "Loan subledger equals the GL control accounts",
         "message_km": "សៀវភៅរងកម្ចីស្មើនឹងគណនីត្រួតពិនិត្យសៀវភៅធំ"},
    ]


@router.get("/periods")
async def list_periods(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    await get_period(db, date.today())
    await db.commit()
    rows = (await db.execute(select(AccountingPeriod).order_by(AccountingPeriod.code.desc()))).scalars().all()
    names = await _names(db)
    return ok([_pout(p, names) for p in rows])


@router.get("/periods/{code}/checks")
async def period_checks(code: str, current_user: CurrentUser = Depends(require_permission("accounting", "view")),
                        db: AsyncSession = Depends(get_db)):
    p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.code == code))).scalar_one_or_none()
    if not p:
        raise not_found("Period")
    return ok(await _close_checks(db, p))


@router.post("/periods/{code}/close")
async def close_period(code: str, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "process")),
                       db: AsyncSession = Depends(get_db)):
    p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.code == code))).scalar_one_or_none()
    if not p:
        raise not_found("Period")
    if p.status != "OPEN":
        raise conflict("INVALID_STATE", "Period is already closed", "គ្រានេះបានបិទរួច")
    checks = await _close_checks(db, p)
    failed = [c for c in checks if not c["ok"]]
    if failed:
        raise conflict("PERIOD_CLOSE_CHECKS_FAILED", "; ".join(c["message"] for c in failed), "មិនទាន់អាចបិទគ្រាបាន",
                       [c["code"] for c in failed])
    p.status, p.closed_by, p.closed_at = "CLOSED", current_user.id, _now()
    await _audit(db, request, current_user, "CLOSE", "AccountingPeriod", p.id, {"status": "OPEN"}, {"status": "CLOSED"})
    await db.commit()
    return ok(_pout(p, await _names(db)))


@router.post("/periods/{code}/reopen")
async def reopen_period(code: str, payload: ReasonIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("accounting", "approve")),
                        db: AsyncSession = Depends(get_db)):
    """BR-ACC-005: reopening needs the Business Owner's approval and is audited."""
    p = (await db.execute(select(AccountingPeriod).where(AccountingPeriod.code == code))).scalar_one_or_none()
    if not p:
        raise not_found("Period")
    if p.status != "CLOSED":
        raise conflict("INVALID_STATE", "Period is open", "គ្រានេះកំពុងបើក")
    p.status, p.reopened_by, p.reopen_reason = "OPEN", current_user.id, payload.reason
    await _audit(db, request, current_user, "REOPEN", "AccountingPeriod", p.id, {"status": "CLOSED"}, {"status": "OPEN"}, payload.reason)
    await db.commit()
    return ok(_pout(p, await _names(db)))


# ============================================================================ reconciliation (FR-ACC-013) and end of day
@router.get("/reconciliation")
async def reconciliation(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    return ok(await svc.reconcile(db))


@router.get("/eod")
async def list_eod(current_user: CurrentUser = Depends(require_permission("accounting", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(EodRun).order_by(EodRun.business_date.desc()).limit(60))).scalars().all()
    last = await eod_svc.last_completed(db)
    names = await _names(db)
    today = date.today()
    return ok({"last_completed": last.isoformat() if last else None, "today": today.isoformat(),
               "runs": [eod_svc.run_out(r, names) for r in rows]})


class EodIn(BaseModel):
    business_date: date


@router.post("/eod")
async def run_eod(payload: EodIn, request: Request, current_user: CurrentUser = Depends(require_permission("accounting", "process")),
                  db: AsyncSession = Depends(get_db)):
    runs = await eod_svc.run_eod(db, request, current_user, payload.business_date)
    names = await _names(db)
    return ok([eod_svc.run_out(r, names) for r in runs])
