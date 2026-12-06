"""Borrower self-service portal (phase 7; no SRS screen, design in docs/TRACEABILITY.md).

Sign-in: POST /portal/auth/request-otp {phone} -> a 6-digit code by SMS (valid 5 minutes, 5 tries); POST /portal/auth/verify
{phone, code} -> a portal token (type "portal", 30 minutes). The answer to request-otp never says whether the phone is
enrolled. Staff tokens are refused by the portal and portal tokens by every staff endpoint (get_current_user wants type
"access"). Everything the borrower sees is read-only and limited to their own loans; each view is audited.
Staff: enrol, list, unlock, revoke and re-activate portal accounts (module "portal").
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
import secrets
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import crypto
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.core.hardening import limit_by_ip
from app.core.security import decode_token
from app.models.auth import Branch, User
from app.models.borrowers import Borrower
from app.models.ledger import LoanInstallment, Repayment
from app.models.origination import Loan
from app.models.portal import PORTAL_TRANSITIONS, PortalAccount, PortalOtp
from app.models.servicing import Communication
from app.schemas.common import ok
from app.services import reports as rp
from app.services import servicing as svc
from app.services.common import assert_transition, get_system_settings, record_audit_log
from app.services.export_service import render_document_pdf
from app.services.receipts import render_receipt

router = APIRouter(tags=["Borrower portal"])
OTP_MINUTES, OTP_TRIES, LOCK_AFTER, LOCK_MINUTES, OTP_PER_HOUR = 5, 5, 10, 30, 5
VISIBLE_LOANS = ("ACTIVE", "WRITTEN_OFF", "CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "CLOSED_RESTRUCTURED", "CLOSED_REFINANCED")
_bearer = HTTPBearer(auto_error=False)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def norm_phone(v: str) -> str:
    d = "".join(c for c in (v or "") if c.isdigit())
    if d.startswith("855"):
        d = "0" + d[3:]
    elif d and not d.startswith("0"):
        d = "0" + d
    return d


def _mask(phone: str) -> str:
    return phone[:3] + "*" * max(len(phone) - 6, 0) + phone[-3:] if len(phone) > 6 else phone


def _code_hash(account_id: uuid.UUID, code: str) -> str:
    return crypto.search_hash(f"{account_id.hex}{code}")


async def _audit(db, request, action, entity, entity_id, new=None, user: Optional[CurrentUser] = None, old=None, reason=None, borrower=None):
    await record_audit_log(db, user_id=user.id if user else None, role_code=user.role_code if user else "BORROWER",
                           client_ip=get_client_ip(request), endpoint=str(request.url.path), action=action, entity_type=entity,
                           entity_id=str(entity_id), old_values=old, new_values={**(new or {}), **({"borrower": borrower} if borrower else {})},
                           reason=reason)


# ============================================================================ portal session
class PortalSession:
    def __init__(self, account: PortalAccount, borrower: Borrower):
        self.account, self.borrower = account, borrower


async def portal_account(credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
                         db: AsyncSession = Depends(get_db)) -> PortalSession:
    """Dependency for borrower endpoints: a valid portal token of an active account."""
    bad = AppException(401, "PORTAL_SESSION_EXPIRED", "Please sign in again", "សូមចូលម្ដងទៀត")
    if not credentials:
        raise bad
    try:
        payload = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise bad
    if payload.get("type") != "portal" or not payload.get("sub"):
        raise bad
    acc = (await db.execute(select(PortalAccount).where(PortalAccount.id == uuid.UUID(payload["sub"])))).scalar_one_or_none()
    if not acc or acc.status != "ACTIVE" or payload.get("ver") != acc.token_version:
        raise bad
    b = (await db.execute(select(Borrower).where(Borrower.id == acc.borrower_id))).scalar_one()
    return PortalSession(acc, b)


def _token(acc: PortalAccount) -> tuple[str, int]:
    s = get_settings()
    now = _now()
    minutes = s.PORTAL_TOKEN_MINUTES
    payload = {"sub": str(acc.id), "type": "portal", "ver": acc.token_version, "borrower": str(acc.borrower_id),
               "jti": str(uuid.uuid4()), "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=minutes)).timestamp())}
    return jwt.encode(payload, s.JWT_SECRET_KEY, algorithm=s.JWT_ALGORITHM), minutes * 60


class OtpRequestIn(BaseModel):
    phone: str = Field(..., min_length=6, max_length=20)
    lang: Optional[str] = Field(None, pattern="^(en|km)$")


@router.post("/portal/auth/request-otp", dependencies=[Depends(limit_by_ip("portal_otp", "PORTAL_OTP_PER_IP_PER_HOUR", 3600))])
async def request_otp(payload: OtpRequestIn, request: Request, db: AsyncSession = Depends(get_db)):
    phone = norm_phone(payload.phone)
    out = {"sent": True, "expires_in": OTP_MINUTES * 60,
           "message": "If this phone is registered for the portal, a sign-in code has been sent by SMS."}
    acc = (await db.execute(select(PortalAccount).where(PortalAccount.phone == phone, PortalAccount.status == "ACTIVE"))).scalar_one_or_none()
    if acc is None or (acc.locked_until and _aware(acc.locked_until) > _now()):
        return ok(out)  # same answer: no enumeration of enrolled phones
    recent = (await db.execute(select(func.count()).select_from(PortalOtp).where(
        PortalOtp.account_id == acc.id, PortalOtp.created_at >= _now() - timedelta(hours=1)))).scalar_one()
    if recent >= OTP_PER_HOUR:
        raise AppException(429, "TOO_MANY_CODES", "Too many codes requested. Try again in an hour.", "ស្នើលេខកូដច្រើនពេក សូមព្យាយាមម្ដងទៀតក្រោយមួយម៉ោង")
    for old in (await db.execute(select(PortalOtp).where(PortalOtp.account_id == acc.id, PortalOtp.used_at.is_(None)))).scalars().all():
        old.used_at = _now()  # only the newest code works
    code = f"{secrets.randbelow(1_000_000):06d}"
    otp = PortalOtp(account_id=acc.id, code_hash="-", expires_at=_now() + timedelta(minutes=OTP_MINUTES))
    db.add(otp)
    await db.flush()
    otp.code_hash = _code_hash(otp.id, code)
    b = (await db.execute(select(Borrower).where(Borrower.id == acc.borrower_id))).scalar_one()
    lang = payload.lang or ("km" if (b.preferred_lang or "km").startswith("km") else "en")
    s = await get_system_settings(db)
    text = (f"{s.org_name_km or s.org_name_en}: លេខកូដចូលរបស់អ្នកគឺ {code} ។ មានសុពលភាព {OTP_MINUTES} នាទី។ កុំប្រាប់អ្នកណា។" if lang == "km"
            else f"{s.org_name_en}: your sign-in code is {code}. It expires in {OTP_MINUTES} minutes. Do not share it.")
    msg = Communication(borrower_id=b.id, loan_id=None, event_key=f"portal-otp:{otp.id}", template_code="PORTAL_OTP", channel="SMS",
                        language=lang, recipient=acc.phone, body=text, status="QUEUED")
    from app.services.comms import _send
    outcome, err = await _send(s.extra or {}, msg)
    msg.body = "Portal sign-in code (hidden)"  # the code itself is never kept in clear
    msg.attempts = 1 if outcome != "UNCONFIGURED" else 0
    msg.status, msg.last_error = {"SENT": ("SENT", None), "ERROR": ("FAILED", err), "UNCONFIGURED": ("BLOCKED", err)}[outcome]
    if outcome == "SENT":
        msg.sent_at = _now()
    db.add(msg)
    await _audit(db, request, "PORTAL_OTP", "PortalAccount", acc.id, {"sms": msg.status}, borrower=b.customer_code)
    await db.commit()
    if not get_settings().is_production:
        out["dev_code"] = code  # no SMS provider in development: the code is returned for testing only
    return ok(out)


class VerifyIn(BaseModel):
    phone: str = Field(..., min_length=6, max_length=20)
    code: str = Field(..., pattern=r"^\d{6}$")


@router.post("/portal/auth/verify", dependencies=[Depends(limit_by_ip("portal_verify", "PORTAL_VERIFY_PER_MIN", 60))])
async def verify_otp(payload: VerifyIn, request: Request, db: AsyncSession = Depends(get_db)):
    wrong = AppException(401, "INVALID_CODE", "The code is wrong or has expired", "លេខកូដខុស ឬផុតកំណត់")
    acc = (await db.execute(select(PortalAccount).where(PortalAccount.phone == norm_phone(payload.phone),
                                                        PortalAccount.status == "ACTIVE"))).scalar_one_or_none()
    if acc is None:
        raise wrong
    if acc.locked_until and _aware(acc.locked_until) > _now():
        raise AppException(423, "PORTAL_LOCKED", "Too many wrong codes. Try again later or contact your branch.",
                           "បញ្ចូលលេខកូដខុសច្រើនដង សូមព្យាយាមពេលក្រោយ ឬទាក់ទងសាខា")
    otp = (await db.execute(select(PortalOtp).where(PortalOtp.account_id == acc.id, PortalOtp.used_at.is_(None))
                            .order_by(PortalOtp.created_at.desc()))).scalars().first()
    if otp is None or _aware(otp.expires_at) < _now() or otp.attempts >= OTP_TRIES or otp.code_hash != _code_hash(otp.id, payload.code):
        if otp is not None:
            otp.attempts += 1
            if otp.attempts >= OTP_TRIES:
                otp.used_at = _now()
        acc.failed_codes += 1
        if acc.failed_codes >= LOCK_AFTER:
            acc.locked_until, acc.failed_codes = _now() + timedelta(minutes=LOCK_MINUTES), 0
        await _audit(db, request, "PORTAL_LOGIN_FAILED", "PortalAccount", acc.id, {"failed_codes": acc.failed_codes,
                     "locked": bool(acc.locked_until and _aware(acc.locked_until) > _now())})
        await db.commit()
        raise wrong
    otp.used_at = _now()
    acc.failed_codes, acc.locked_until, acc.last_login_at = 0, None, _now()
    b = (await db.execute(select(Borrower).where(Borrower.id == acc.borrower_id))).scalar_one()
    await _audit(db, request, "PORTAL_LOGIN", "PortalAccount", acc.id, None, borrower=b.customer_code)
    await db.commit()
    token, ttl = _token(acc)
    return ok({"access_token": token, "token_type": "bearer", "expires_in": ttl,
               "borrower": {"name_en": b.name_en, "name_km": b.name_km, "customer_code": b.customer_code, "preferred_lang": b.preferred_lang}})


@router.post("/portal/auth/logout")
async def portal_logout(request: Request, ps: PortalSession = Depends(portal_account), db: AsyncSession = Depends(get_db)):
    """Ends every portal session of this borrower (the token version changes)."""
    ps.account.token_version += 1
    await _audit(db, request, "PORTAL_LOGOUT", "PortalAccount", ps.account.id, None, borrower=ps.borrower.customer_code)
    await db.commit()
    return ok({"signed_out": True})


# ============================================================================ borrower views (read-only)
async def _my_loan(db, ps: PortalSession, loan_id: uuid.UUID) -> Loan:
    loan = (await db.execute(select(Loan).where(Loan.id == loan_id, Loan.borrower_id == ps.borrower.id,
                                                Loan.status.in_(VISIBLE_LOANS)))).scalar_one_or_none()
    if not loan:
        raise not_found("Loan")
    return loan


@router.get("/portal/me")
async def me(ps: PortalSession = Depends(portal_account), db: AsyncSession = Depends(get_db)):
    b = ps.borrower
    loans = (await db.execute(select(Loan).where(Loan.borrower_id == b.id, Loan.status.in_(VISIBLE_LOANS))
                              .order_by(Loan.disbursement_date.desc()))).scalars().all()
    out = []
    today = date.today()
    for l in loans:
        ctx = await svc.load_ctx(db, l, None)
        v = svc.cache_view(ctx, today)
        nxt = next((i for i in ctx.insts if sum((svc.unpaid(i, c) for c in svc.ALLOC), Decimal("0")) > 0), None) \
            if l.status in ("ACTIVE", "WRITTEN_OFF") else None
        out.append({"id": str(l.id), "account_no": l.account_no, "status": l.status, "currency": l.currency, "principal": str(l.principal),
                    "disbursement_date": l.disbursement_date.isoformat(),
                    "maturity_date": ctx.insts[-1].due_date.isoformat() if ctx.insts else None,
                    "principal_outstanding": v.get("principal_outstanding"), "total_due": v.get("total_due"),
                    "amount_overdue": v.get("amount_overdue"), "dpd": v.get("dpd", 0),
                    "next_due_date": nxt.payment_due_date.isoformat() if nxt else None,
                    "next_due_amount": str(sum((svc.unpaid(nxt, c) for c in svc.ALLOC), Decimal("0"))) if nxt else None})
    br = (await db.execute(select(Branch).where(Branch.id == b.branch_id))).scalar_one_or_none()
    return ok({"name_en": b.name_en, "name_km": b.name_km, "customer_code": b.customer_code, "phone": _mask(ps.account.phone),
               "preferred_lang": b.preferred_lang, "branch": {"name_en": br.name_en, "name_km": br.name_km, "phone": br.phone} if br else None,
               "loans": out})


@router.get("/portal/loans/{loan_id}")
async def my_loan(loan_id: uuid.UUID, request: Request, ps: PortalSession = Depends(portal_account), db: AsyncSession = Depends(get_db)):
    from app.api.v1.repayments import _inst
    loan = await _my_loan(db, ps, loan_id)
    ctx = await svc.load_ctx(db, loan, None)
    today = date.today()
    reps = (await db.execute(select(Repayment).where(Repayment.loan_id == loan.id, Repayment.method != "UNAPPLIED")
                             .order_by(Repayment.value_date.desc(), Repayment.created_at.desc()))).scalars().all()
    await _audit(db, request, "PORTAL_VIEW_LOAN", "Loan", loan.id, {"account_no": loan.account_no}, borrower=ps.borrower.customer_code)
    await db.commit()
    keep = ("no", "due_date", "payment_due_date", "principal", "interest", "fee", "penalty", "total", "total_unpaid", "status", "days_overdue")
    return ok({"id": str(loan.id), "account_no": loan.account_no, "status": loan.status, "currency": loan.currency,
               "principal": str(loan.principal), "rate": str(loan.rate), "rate_unit": loan.rate_unit, "term": loan.term,
               "frequency": loan.frequency, "disbursement_date": loan.disbursement_date.isoformat(),
               "maturity_date": ctx.insts[-1].due_date.isoformat() if ctx.insts else None,
               "balances": svc.cache_view(ctx, today),
               "installments": [{k: v for k, v in _inst(i, today).items() if k in keep} for i in ctx.insts],
               "repayments": [{"id": str(r.id), "receipt_no": r.receipt_no, "value_date": r.value_date.isoformat(), "amount": str(r.amount),
                               "currency": r.currency, "method": r.method, "status": r.status, "kind": r.kind} for r in reps]})


@router.get("/portal/loans/{loan_id}/statement")
async def my_statement(loan_id: uuid.UUID, request: Request, date_from: Optional[date] = None, date_to: Optional[date] = None,
                       format: str = "json", ps: PortalSession = Depends(portal_account), db: AsyncSession = Depends(get_db)):
    loan = await _my_loan(db, ps, loan_id)
    a = date_from or loan.disbursement_date or date.today()
    b = min(date_to or date.today(), date.today())
    if a > b:
        raise unprocessable("VALIDATION_FAILED", "The start date is after the end date", "ថ្ងៃចាប់ផ្ដើមក្រោយថ្ងៃបញ្ចប់")
    st = await rp.statement(db, loan, a, b)
    await _audit(db, request, "PORTAL_STATEMENT", "Loan", loan.id, {"from": a.isoformat(), "to": b.isoformat(), "format": format},
                 borrower=ps.borrower.customer_code)
    await db.commit()
    if format != "pdf":
        return ok({"account_no": loan.account_no, "currency": loan.currency, "date_from": a.isoformat(), "date_to": b.isoformat(), **st})
    s = await get_system_settings(db)
    bw = ps.borrower
    rows = [[date.fromisoformat(r["date"]).strftime("%d/%m/%Y"), r["type"], str(r["reference"]), f"{Decimal(r['amount']):,.2f}",
             f"{Decimal(r['principal_balance']):,.2f}", f"{Decimal(r['total_balance']):,.2f}"] for r in st["rows"]]
    data = render_document_pdf(title="Loan statement", subtitle=f"{loan.account_no} · {a:%d/%m/%Y} – {b:%d/%m/%Y}", org_name=s.org_name_en,
                               org_info=f"{s.address} · {s.phone}",
                               meta_lines=[("Borrower", f"{bw.name_en} ({bw.customer_code})"), ("Loan", loan.account_no), ("Currency", loan.currency),
                                           ("Opening balance owed", f"{Decimal(st['opening_total']):,.2f}")],
                               headers=["Date", "Transaction", "Reference", "Amount", "Principal balance", "Total owed"], rows=rows,
                               totals=[("Closing balance owed", f"{Decimal(st['closing_total']):,.2f} {loan.currency}")],
                               footer_note="Downloaded from the borrower portal. Please report any difference to your branch within 30 days.")
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="statement-{loan.account_no}.pdf"'})


@router.get("/portal/repayments/{rid}/receipt")
async def my_receipt(rid: uuid.UUID, request: Request, ps: PortalSession = Depends(portal_account), db: AsyncSession = Depends(get_db)):
    """Always marked COPY: the original is the one printed at the branch. The print counter is not changed."""
    r = (await db.execute(select(Repayment).options(selectinload(Repayment.allocations)).where(Repayment.id == rid))).scalar_one_or_none()
    if not r or r.method == "UNAPPLIED":
        raise not_found("Receipt")
    loan = await _my_loan(db, ps, r.loan_id)
    br = (await db.execute(select(Branch).where(Branch.id == loan.branch_id))).scalar_one_or_none()
    s = await get_system_settings(db)
    b = ps.borrower
    data = {"company_name": s.org_name_en, "branch_name": br.name_en if br else "", "receipt_no": r.receipt_no,
            "value_date": r.value_date.isoformat(), "borrower_name": b.name_en, "borrower_name_km": b.name_km,
            "customer_code": b.customer_code, "account_no": loan.account_no, "method": r.method,
            "external_reference": r.external_reference, "amount": str(r.amount), "currency": r.currency, "status": r.status,
            "allocations": [{"installment_no": a.installment_no, "component": a.component, "amount": str(a.amount)}
                            for a in r.allocations if (not a.reversed) == (r.status == "COMPLETED")][:40],
            "balances_after": r.balances_after, "cashier": "", "printed_at": _now().strftime("%d/%m/%Y %H:%M UTC"), "print_no": 0}
    pdf = render_receipt(data, copy=True)
    await _audit(db, request, "PORTAL_RECEIPT", "Repayment", r.id, {"receipt_no": r.receipt_no}, borrower=b.customer_code)
    await db.commit()
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{r.receipt_no}-COPY.pdf"'})


# ============================================================================ staff: enrolment
def _acc(a: PortalAccount, b: Optional[Borrower], names: dict, user: Optional[CurrentUser] = None) -> dict:
    acts = []
    if user:
        if a.status == "ACTIVE" and user.has_permission("portal", "cancel"):
            acts.append("revoke")
        if a.status == "REVOKED" and user.has_permission("portal", "update"):
            acts.append("reactivate")
        if a.status == "ACTIVE" and a.locked_until and _aware(a.locked_until) > _now() and user.has_permission("portal", "update"):
            acts.append("unlock")
    return {"id": str(a.id), "borrower_id": str(a.borrower_id), "customer_code": b.customer_code if b else None,
            "name_en": b.name_en if b else None, "name_km": b.name_km if b else None, "phone": a.phone, "status": a.status,
            "locked": bool(a.locked_until and _aware(a.locked_until) > _now()),
            "last_login_at": a.last_login_at.isoformat() if a.last_login_at else None, "revoked_reason": a.revoked_reason,
            "enrolled_by": names.get(a.created_by), "enrolled_at": a.created_at.isoformat() if a.created_at else None, "actions": acts}


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


@router.get("/portal/accounts")
async def list_accounts(q: Optional[str] = None, status: Optional[str] = None,
                        current_user: CurrentUser = Depends(require_permission("portal", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(PortalAccount, Borrower).join(Borrower, Borrower.id == PortalAccount.borrower_id).order_by(PortalAccount.created_at.desc()).limit(500)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Borrower.branch_id == scope)
    if status:
        stmt = stmt.where(PortalAccount.status == status)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Borrower.name_en.ilike(like) | Borrower.customer_code.ilike(like) | PortalAccount.phone.ilike(f"%{norm_phone(q) or q}%"))
    names = await _names(db)
    return ok([_acc(a, b, names, current_user) for a, b in (await db.execute(stmt)).all()])


class EnrolIn(BaseModel):
    borrower_id: uuid.UUID


@router.post("/portal/accounts", status_code=201)
async def enrol(payload: EnrolIn, request: Request, current_user: CurrentUser = Depends(require_permission("portal", "create")),
                db: AsyncSession = Depends(get_db)):
    b = (await db.execute(select(Borrower).where(Borrower.id == payload.borrower_id))).scalar_one_or_none()
    if not b:
        raise not_found("Borrower")
    ensure_in_scope(current_user, b.branch_id, "Borrower")
    if (await db.execute(select(PortalAccount).where(PortalAccount.borrower_id == b.id))).scalar_one_or_none():
        raise conflict("ALREADY_ENROLLED", "This borrower already has a portal account", "អ្នកខ្ចីនេះមានគណនីរួចហើយ")
    phone = norm_phone(b.phone)
    if len(phone) < 8:
        raise unprocessable("VALIDATION_FAILED", "The borrower has no valid mobile number", "អ្នកខ្ចីគ្មានលេខទូរស័ព្ទត្រឹមត្រូវ")
    if (await db.execute(select(PortalAccount).where(PortalAccount.phone == phone, PortalAccount.status == "ACTIVE"))).scalar_one_or_none():
        raise conflict("PHONE_IN_USE", "Another borrower's portal account uses this phone number", "លេខទូរស័ព្ទនេះប្រើដោយអ្នកខ្ចីផ្សេង")
    a = PortalAccount(borrower_id=b.id, phone=phone, status="ACTIVE", created_by=current_user.id)
    db.add(a)
    await db.flush()
    await _audit(db, request, "ENROL", "PortalAccount", a.id, {"borrower": b.customer_code, "phone": _mask(phone)}, user=current_user)
    await db.commit()
    return ok(_acc(a, b, await _names(db), current_user))


async def _account(db, aid: uuid.UUID, user: CurrentUser) -> tuple[PortalAccount, Borrower]:
    row = (await db.execute(select(PortalAccount, Borrower).join(Borrower, Borrower.id == PortalAccount.borrower_id)
                            .where(PortalAccount.id == aid))).first()
    if not row:
        raise not_found("Portal account")
    ensure_in_scope(user, row[1].branch_id, "Portal account")
    return row[0], row[1]


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


@router.post("/portal/accounts/{aid}/revoke")
async def revoke(aid: uuid.UUID, payload: ReasonIn, request: Request, current_user: CurrentUser = Depends(require_permission("portal", "cancel")),
                 db: AsyncSession = Depends(get_db)):
    a, b = await _account(db, aid, current_user)
    assert_transition(PORTAL_TRANSITIONS, a.status, "REVOKED", "Portal account")
    a.status, a.revoked_reason, a.token_version = "REVOKED", payload.reason, a.token_version + 1
    await _audit(db, request, "REVOKE", "PortalAccount", a.id, {"status": "REVOKED"}, user=current_user, old={"status": "ACTIVE"}, reason=payload.reason)
    await db.commit()
    return ok(_acc(a, b, await _names(db), current_user))


@router.post("/portal/accounts/{aid}/reactivate")
async def reactivate(aid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("portal", "update")),
                     db: AsyncSession = Depends(get_db)):
    a, b = await _account(db, aid, current_user)
    assert_transition(PORTAL_TRANSITIONS, a.status, "ACTIVE", "Portal account")
    phone = norm_phone(b.phone)  # the borrower's current number
    if (await db.execute(select(PortalAccount).where(PortalAccount.phone == phone, PortalAccount.status == "ACTIVE", PortalAccount.id != a.id))).scalar_one_or_none():
        raise conflict("PHONE_IN_USE", "Another borrower's portal account uses this phone number", "លេខទូរស័ព្ទនេះប្រើដោយអ្នកខ្ចីផ្សេង")
    a.status, a.phone, a.revoked_reason, a.failed_codes, a.locked_until = "ACTIVE", phone, None, 0, None
    await _audit(db, request, "REACTIVATE", "PortalAccount", a.id, {"status": "ACTIVE", "phone": _mask(phone)}, user=current_user, old={"status": "REVOKED"})
    await db.commit()
    return ok(_acc(a, b, await _names(db), current_user))


@router.post("/portal/accounts/{aid}/unlock")
async def unlock(aid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("portal", "update")),
                 db: AsyncSession = Depends(get_db)):
    a, b = await _account(db, aid, current_user)
    a.locked_until, a.failed_codes = None, 0
    await _audit(db, request, "UNLOCK", "PortalAccount", a.id, {"locked": False}, user=current_user)
    await db.commit()
    return ok(_acc(a, b, await _names(db), current_user))
