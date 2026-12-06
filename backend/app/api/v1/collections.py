"""COLL (§6.15, PG-13/PG-16): delinquency overview, collection cases and assignment, contacts with safeguards
(allowed hours, daily limit, third-party consent — FR-COLL-009), promises to pay."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import Branch, Role, User
from app.models.borrowers import Borrower
from app.models.ledger import LoanBalance, LoanInstallment
from app.models.origination import Loan
from app.models.products import LoanProduct, LoanProductVersion
from app.models.servicing import (
    CONTACT_CHANNELS, CONTACT_OUTCOMES, CONTACT_PERSONS, THIRD_PARTIES, CollectionCase, CollectionContact, PromiseToPay,
)
from app.schemas.common import ok
from app.services import collections as coll
from app.services import servicing as svc
from app.services.comms import consent_of
from app.services.common import record_audit_log
from app.services.posting import q2

router = APIRouter(tags=["Collections"])
ZERO = Decimal("0.00")


def _now():
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


async def _loan(db, loan_id: uuid.UUID, user: CurrentUser) -> Loan:
    l = (await db.execute(select(Loan).where(Loan.id == loan_id))).scalar_one_or_none()
    if not l:
        raise not_found("Loan")
    ensure_in_scope(user, l.branch_id, "Loan")
    return l


# ============================================================================ overview (buckets, PAR)
@router.get("/collections/summary")
async def summary(as_of: Optional[date] = None, branch_id: Optional[uuid.UUID] = None,
                  current_user: CurrentUser = Depends(require_permission("collections", "view")), db: AsyncSession = Depends(get_db)):
    d = as_of or date.today()
    scope = branch_scope(current_user) or branch_id
    cfg = await coll.config(db)
    rows = await coll.portfolio_rows(db, d, scope)
    by_ccy: dict = {}
    for loan, p, dpd in rows:
        by_ccy.setdefault(loan.currency, []).append((p, dpd))
    buckets, pars = {}, {}
    for ccy, items in by_ccy.items():
        bk = {b[0]: {"bucket": b[0], "loans": 0, "outstanding": ZERO} for b in cfg["buckets"]}
        for p, dpd in items:
            x = bk[coll.bucket_of(dpd, cfg["buckets"])]
            x["loans"] += 1
            x["outstanding"] = q2(x["outstanding"] + p)
        buckets[ccy] = [{**v, "outstanding": str(v["outstanding"])} for v in bk.values()]
        pars[ccy] = [coll.par(items, n) for n in cfg["par_thresholds"]]
    cases = select(func.count(CollectionCase.id)).where(CollectionCase.status == "OPEN")
    mine = cases.where(CollectionCase.assigned_to == current_user.id)
    if scope:
        cases = cases.where(CollectionCase.branch_id == scope)
    today = date.today()
    promises_due = select(func.count(PromiseToPay.id)).where(PromiseToPay.status == "PENDING", PromiseToPay.promised_date <= today + timedelta(days=7))
    return ok({"as_of": d.isoformat(), "buckets": buckets, "par": pars, "open_cases": (await db.execute(cases)).scalar_one(),
               "my_cases": (await db.execute(mine)).scalar_one(), "promises_due_7d": (await db.execute(promises_due)).scalar_one(),
               "definitions": {"dpd": "Reporting date minus the due date of the oldest installment with unpaid principal and interest above "
                                      f"the tolerance ({cfg['dpd_tolerance']})",
                               "par": "PAR(n) = principal outstanding of loans with DPD > n ÷ principal outstanding of active loans; written-off loans excluded"}})


# ============================================================================ cases
def _case(c: CollectionCase, loan: Loan, b: Borrower, names: dict, extra: Optional[dict] = None) -> dict:
    out = {"id": str(c.id), "loan_id": str(loan.id), "account_no": loan.account_no, "currency": loan.currency, "status": c.status,
           "borrower_id": str(b.id), "borrower_name_en": b.name_en, "borrower_name_km": b.name_km, "borrower_code": b.customer_code,
           "phone": b.phone, "phone_alt": b.phone_alt, "opened_on": c.opened_on.isoformat(), "closed_on": c.closed_on.isoformat() if c.closed_on else None,
           "dpd": c.dpd, "max_dpd": c.max_dpd, "bucket": c.bucket, "escalation_level": c.escalation_level,
           "assigned_to": str(c.assigned_to) if c.assigned_to else None, "assigned_name": names.get(c.assigned_to),
           "assignment_mode": c.assignment_mode, "next_follow_up": c.next_follow_up.isoformat() if c.next_follow_up else None,
           "close_reason": c.close_reason}
    if extra:
        out.update(extra)
    return out


@router.get("/collections/cases")
async def list_cases(status: Optional[str] = "OPEN", mine: bool = False, bucket: Optional[str] = None, q: Optional[str] = None,
                     current_user: CurrentUser = Depends(require_permission("collections", "view")), db: AsyncSession = Depends(get_db)):
    stmt = (select(CollectionCase, Loan, Borrower).join(Loan, Loan.id == CollectionCase.loan_id).join(Borrower, Borrower.id == Loan.borrower_id)
            .order_by(CollectionCase.dpd.desc()).limit(500))
    if status:
        stmt = stmt.where(CollectionCase.status == status)
    if mine or current_user.role_code == "COLLOFF":  # a collection officer sees assigned accounts (FR-COLL-004)
        stmt = stmt.where(CollectionCase.assigned_to == current_user.id)
    if bucket:
        stmt = stmt.where(CollectionCase.bucket == bucket)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Loan.account_no.ilike(like), Borrower.name_en.ilike(like), Borrower.name_km.ilike(like),
                              Borrower.customer_code.ilike(like), Borrower.phone.ilike(like)))
    if (s := branch_scope(current_user)) is not None:
        stmt = stmt.where(CollectionCase.branch_id == s)
    names = await _names(db)
    rows = (await db.execute(stmt)).all()
    out = []
    today = date.today()
    for c, l, b in rows:
        bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == l.id))).scalar_one_or_none()
        insts = (await db.execute(select(LoanInstallment).where(LoanInstallment.loan_id == l.id,
                                                                LoanInstallment.schedule_version == (bal.schedule_version if bal else 1)))).scalars().all()
        last = (await db.execute(select(CollectionContact).where(CollectionContact.loan_id == l.id)
                                 .order_by(CollectionContact.contacted_at.desc()))).scalars().first()
        promise = (await db.execute(select(PromiseToPay).where(PromiseToPay.loan_id == l.id, PromiseToPay.status == "PENDING"))).scalars().first()
        out.append(_case(c, l, b, names, {"amount_overdue": str(svc.amount_overdue(insts, today + timedelta(days=1))),
                                          "principal_outstanding": str(bal.principal_outstanding) if bal else "0.00",
                                          "last_contact": {"at": last.contacted_at.isoformat(), "outcome": last.outcome} if last else None,
                                          "promise": {"amount": str(promise.amount), "date": promise.promised_date.isoformat()} if promise else None}))
    return ok(out)


class AssignIn(BaseModel):
    user_id: uuid.UUID
    reason: Optional[str] = Field(default=None, max_length=300)


@router.post("/collections/cases/{cid}/assign")
async def assign(cid: uuid.UUID, payload: AssignIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("collections", "approve")), db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(CollectionCase).where(CollectionCase.id == cid))).scalar_one_or_none()
    if not c:
        raise not_found("Collection case")
    ensure_in_scope(current_user, c.branch_id, "Collection case")
    u = (await db.execute(select(User).where(User.id == payload.user_id, User.is_active.is_(True)))).scalar_one_or_none()
    role = (await db.execute(select(Role).where(Role.id == u.role_id))).scalar_one() if u else None
    if not u or role.code not in ("COLLOFF", "LOANOFF", "BRMGR"):
        raise unprocessable("VALIDATION_FAILED", "Assign to an active collection officer, loan officer or branch manager", "សូមជ្រើសរើសមន្ត្រី")
    old = str(c.assigned_to) if c.assigned_to else None
    c.assigned_to, c.assigned_at, c.assignment_mode = u.id, _now(), "MANUAL"
    await _audit(db, request, current_user, "ASSIGN", "CollectionCase", c.id, {"assigned_to": old}, {"assigned_to": u.username}, payload.reason)
    from app.api.v1.notifications import notify
    loan = (await db.execute(select(Loan).where(Loan.id == c.loan_id))).scalar_one()
    await notify(db, title=f"Overdue account assigned: {loan.account_no}", message=f"{c.dpd} days past due", severity="INFO",
                 href="/collections", user_id=u.id, entity_type="Loan", entity_id=str(loan.id))
    await db.commit()
    return ok({"id": str(c.id), "assigned_to": str(u.id), "assigned_name": u.username})


@router.get("/collections/officers")
async def officers(current_user: CurrentUser = Depends(require_permission("collections", "view")), db: AsyncSession = Depends(get_db)):
    roles = {r.id: r.code for r in (await db.execute(select(Role).where(Role.code.in_(("COLLOFF", "LOANOFF", "BRMGR"))))).scalars().all()}
    stmt = select(User).where(User.role_id.in_(list(roles)), User.is_active.is_(True)).order_by(User.username)
    if (s := branch_scope(current_user)) is not None:
        stmt = stmt.where(User.branch_id == s)
    load = dict((await db.execute(select(CollectionCase.assigned_to, func.count(CollectionCase.id)).where(CollectionCase.status == "OPEN")
                                  .group_by(CollectionCase.assigned_to))).all())
    return ok([{"id": str(u.id), "username": u.username, "name": u.full_name_en, "role": roles[u.role_id], "open_cases": load.get(u.id, 0)}
               for u in (await db.execute(stmt)).scalars().all()])


# ============================================================================ loan collection view, contacts, promises
def _contact(x: CollectionContact, names: dict) -> dict:
    return {"id": str(x.id), "channel": x.channel, "contacted_at": x.contacted_at.isoformat(), "person_type": x.person_type,
            "person_name": x.person_name, "outcome": x.outcome, "notes": x.notes,
            "next_follow_up": x.next_follow_up.isoformat() if x.next_follow_up else None, "third_party_consent": x.third_party_consent,
            "outside_hours": x.outside_hours, "officer": names.get(x.created_by)}


def _promise(p: PromiseToPay, names: dict) -> dict:
    return {"id": str(p.id), "amount": str(p.amount), "currency": p.currency, "made_on": p.made_on.isoformat(),
            "promised_date": p.promised_date.isoformat(), "status": p.status, "paid_amount": str(p.paid_amount),
            "note": p.note, "officer": names.get(p.created_by)}


@router.get("/loans/{loan_id}/collections")
async def loan_collections(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("collections", "view")),
                           db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    names = await _names(db)
    cases = (await db.execute(select(CollectionCase).where(CollectionCase.loan_id == loan.id).order_by(CollectionCase.opened_on.desc()))).scalars().all()
    contacts = (await db.execute(select(CollectionContact).where(CollectionContact.loan_id == loan.id)
                                 .order_by(CollectionContact.contacted_at.desc()))).scalars().all()
    promises = (await db.execute(select(PromiseToPay).where(PromiseToPay.loan_id == loan.id).order_by(PromiseToPay.created_at.desc()))).scalars().all()
    from app.models.ledger import LoanBalanceSnapshot
    hist = (await db.execute(select(LoanBalanceSnapshot.business_date, LoanBalanceSnapshot.dpd, LoanBalanceSnapshot.amount_overdue)
                             .where(LoanBalanceSnapshot.loan_id == loan.id).order_by(LoanBalanceSnapshot.business_date.desc()).limit(90))).all()
    consent = await consent_of(db, b.id)
    cfg = await coll.config(db)
    return ok({"cases": [_case(c, loan, b, names) for c in cases], "contacts": [_contact(x, names) for x in contacts],
               "promises": [_promise(p, names) for p in promises],
               "dpd_history": [{"date": d.isoformat(), "dpd": dpd, "amount_overdue": str(a)} for d, dpd, a in hist],
               "references_consent": bool(consent and consent.references_consent),
               "safeguards": {"contact_hours": cfg["contact_hours"], "max_contacts_per_day": cfg["max_contacts_per_day"]}})


class ContactIn(BaseModel):
    channel: Literal[CONTACT_CHANNELS]  # type: ignore[valid-type]
    contacted_at: Optional[datetime] = None
    person_type: Literal[CONTACT_PERSONS] = "BORROWER"  # type: ignore[valid-type]
    person_name: Optional[str] = Field(default=None, max_length=160)
    outcome: Literal[CONTACT_OUTCOMES]  # type: ignore[valid-type]
    notes: Optional[str] = Field(default=None, max_length=2000)
    next_follow_up: Optional[date] = None
    third_party_consent: bool = False
    override_hours: bool = False
    promise_amount: Optional[Decimal] = Field(default=None, gt=0)
    promise_date: Optional[date] = None


@router.post("/loans/{loan_id}/collection-contacts", status_code=201)
async def add_contact(loan_id: uuid.UUID, payload: ContactIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("collections", "create")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    cfg = await coll.config(db)
    at = payload.contacted_at or _now()
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if at > _now() + timedelta(minutes=5):
        raise unprocessable("VALIDATION_FAILED", "The contact time cannot be in the future", "ពេលទំនាក់ទំនងមិនអាចនៅអនាគត")
    local = at + timedelta(hours=cfg["timezone_offset_hours"])
    start, end = cfg["contact_hours"]
    outside = payload.channel in ("PHONE", "VISIT", "SMS") and not (start <= local.hour < end)
    if outside and not (payload.override_hours and current_user.has_permission("collections", "approve")):
        raise unprocessable("CONTACT_OUTSIDE_HOURS", f"Contacts are allowed from {start}:00 to {end}:00 local time",
                            f"ការទំនាក់ទំនងអនុញ្ញាតពីម៉ោង {start}:00 ដល់ {end}:00")
    day0 = datetime(local.year, local.month, local.day, tzinfo=timezone.utc) - timedelta(hours=cfg["timezone_offset_hours"])
    count = (await db.execute(select(func.count(CollectionContact.id)).where(
        CollectionContact.loan_id == loan.id, CollectionContact.contacted_at >= day0, CollectionContact.contacted_at < day0 + timedelta(days=1),
        CollectionContact.channel.in_(("PHONE", "VISIT", "SMS"))))).scalar_one()
    if payload.channel in ("PHONE", "VISIT", "SMS") and count >= cfg["max_contacts_per_day"]:
        raise unprocessable("CONTACT_LIMIT_REACHED", f"The borrower was already contacted {count} time(s) that day",
                            "បានទំនាក់ទំនងអ្នកខ្ចីគ្រប់ចំនួនកំណត់ក្នុងថ្ងៃនេះ")
    if payload.person_type in THIRD_PARTIES:  # FR-COLL-009
        consent = await consent_of(db, loan.borrower_id)
        if not (consent and consent.references_consent) and not payload.third_party_consent:
            raise unprocessable("THIRD_PARTY_CONSENT_REQUIRED", "The borrower has not consented to contact with references; the debt cannot be discussed",
                                "អ្នកខ្ចីមិនទាន់យល់ព្រមឱ្យទាក់ទងអ្នកយោង")
    case = await coll.open_case(db, loan.id)
    x = CollectionContact(case_id=case.id if case else None, loan_id=loan.id, channel=payload.channel, contacted_at=at,
                          person_type=payload.person_type, person_name=payload.person_name, outcome=payload.outcome, notes=payload.notes,
                          next_follow_up=payload.next_follow_up, third_party_consent=payload.third_party_consent, outside_hours=outside,
                          created_by=current_user.id)
    db.add(x)
    await db.flush()
    if case and payload.next_follow_up:
        case.next_follow_up = payload.next_follow_up
    p = None
    if payload.promise_amount and payload.promise_date:
        p = await _make_promise(db, loan, current_user, payload.promise_amount, payload.promise_date, x.id, payload.notes)
    await _audit(db, request, current_user, "CONTACT", "Loan", loan.id, None,
                 {"channel": x.channel, "person": x.person_type, "outcome": x.outcome, "outside_hours": outside,
                  "promise": str(p.amount) if p else None})
    await db.commit()
    return ok(_contact(x, await _names(db)))


class PromiseIn(BaseModel):
    amount: Decimal = Field(gt=0)
    promised_date: date
    note: Optional[str] = Field(default=None, max_length=500)


async def _make_promise(db, loan: Loan, user: CurrentUser, amount: Decimal, when: date, contact_id=None, note=None) -> PromiseToPay:
    today = date.today()
    if when < today or when > today + timedelta(days=60):
        raise unprocessable("VALIDATION_FAILED", "The promised date must be within the next 60 days", "ថ្ងៃសន្យាត្រូវនៅក្នុង ៦០ ថ្ងៃខាងមុខ")
    if (await db.execute(select(PromiseToPay).where(PromiseToPay.loan_id == loan.id, PromiseToPay.status == "PENDING"))).scalars().first():
        raise conflict("PROMISE_PENDING", "A promise is already pending for this loan; cancel it first", "មានការសន្យាកំពុងរង់ចាំរួចហើយ")
    case = await coll.open_case(db, loan.id)
    p = PromiseToPay(case_id=case.id if case else None, loan_id=loan.id, contact_id=contact_id, amount=q2(amount), currency=loan.currency,
                     made_on=today, promised_date=when, status="PENDING", note=note, created_by=user.id)
    db.add(p)
    if case:
        case.next_follow_up = when + timedelta(days=1)
    await db.flush()
    return p


@router.post("/loans/{loan_id}/promises", status_code=201)
async def add_promise(loan_id: uuid.UUID, payload: PromiseIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("collections", "create")), db: AsyncSession = Depends(get_db)):
    loan = await _loan(db, loan_id, current_user)
    p = await _make_promise(db, loan, current_user, payload.amount, payload.promised_date, None, payload.note)
    await _audit(db, request, current_user, "PROMISE", "Loan", loan.id, None, {"amount": str(p.amount), "date": p.promised_date.isoformat()})
    await db.commit()
    return ok(_promise(p, await _names(db)))


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/promises/{pid}/cancel")
async def cancel_promise(pid: uuid.UUID, payload: ReasonIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("collections", "update")), db: AsyncSession = Depends(get_db)):
    p = (await db.execute(select(PromiseToPay).where(PromiseToPay.id == pid))).scalar_one_or_none()
    if not p:
        raise not_found("Promise")
    await _loan(db, p.loan_id, current_user)
    if p.status != "PENDING":
        raise conflict("INVALID_STATE", f"Promise is {p.status}", "ការសន្យានេះមិនស្ថិតក្នុងការរង់ចាំ")
    p.status, p.note = "CANCELLED", f"{p.note or ''} [Cancelled: {payload.reason}]".strip()
    await _audit(db, request, current_user, "CANCEL_PROMISE", "Loan", p.loan_id, {"status": "PENDING"}, {"status": "CANCELLED"}, payload.reason)
    await db.commit()
    return ok(_promise(p, await _names(db)))


@router.post("/collections/evaluate")
async def evaluate(request: Request, current_user: CurrentUser = Depends(require_permission("collections", "approve")),
                   db: AsyncSession = Depends(get_db)):
    """Re-run promise evaluation now (EOD runs it daily)."""
    res = await coll.evaluate_promises(db, date.today())
    await _audit(db, request, current_user, "EVALUATE_PROMISES", "PromiseToPay", "-", None, res)
    await db.commit()
    return ok(res)
