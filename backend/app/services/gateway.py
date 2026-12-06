"""Payment gateway: signature check, event intake, matching to loans and posting (phase 7, provider-neutral).

Webhook contract (all providers, including the built-in TEST provider):
    POST /api/v1/gateway/webhooks/{provider_code}
    X-LMS-Timestamp: unix seconds          (rejected when more than 5 minutes from server time)
    X-LMS-Signature: sha256=<hex HMAC-SHA256(secret, "{timestamp}.{raw body}")>
    body: {"event_id", "type": "payment.succeeded" | "payment.reversed", "transaction_id", "reference",
           "amount", "currency", "paid_at" (ISO 8601), "payer_name"?, "payer_account"?}
The same event_id is accepted once; a repeat returns the stored outcome. The reference is the loan account number
(or the borrower's customer code when the borrower has exactly one active loan).
"""
import hashlib
import hmac
import json
import secrets
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.exceptions import AppException
from app.models.borrowers import Borrower
from app.models.gateway import GatewayPayment, PaymentProvider
from app.models.ledger import Repayment
from app.models.origination import Loan
from app.services import charges as chg
from app.services import servicing as svc
from app.services.common import next_document_number, record_audit_log
from app.services.posting import get_period, q2

TOLERANCE_S = 300
EVENT_TYPES = ("payment.succeeded", "payment.reversed")


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def sign(secret: str, timestamp: str, raw: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def verify(provider: PaymentProvider, timestamp: Optional[str], signature: Optional[str], raw: bytes, now: Optional[float] = None) -> None:
    if not timestamp or not signature:
        raise AppException(401, "INVALID_SIGNATURE", "Missing signature headers", "គ្មានហត្ថលេខា")
    try:
        ts = int(timestamp)
    except ValueError:
        raise AppException(401, "INVALID_SIGNATURE", "Bad timestamp", "ពេលវេលាមិនត្រឹមត្រូវ")
    if abs((now or time.time()) - ts) > TOLERANCE_S:
        raise AppException(401, "STALE_EVENT", "The event timestamp is outside the allowed window", "ព្រឹត្តិការណ៍ហួសពេល")
    expected = sign(crypto.decrypt(provider.secret_enc), timestamp, raw)
    if not hmac.compare_digest(expected, signature.strip()):
        raise AppException(401, "INVALID_SIGNATURE", "The signature does not match", "ហត្ថលេខាមិនត្រូវគ្នា")


def parse(raw: bytes) -> dict:
    try:
        body = json.loads(raw.decode("utf-8"))
        assert isinstance(body, dict)
        out = {"event_id": str(body["event_id"])[:80], "type": str(body.get("type") or "payment.succeeded"),
               "transaction_id": str(body["transaction_id"])[:80], "reference": (str(body.get("reference") or "").strip()[:80] or None),
               "amount": q2(Decimal(str(body["amount"]))), "currency": str(body["currency"]).upper()[:3],
               "paid_at": datetime.fromisoformat(str(body["paid_at"]).replace("Z", "+00:00")),
               "payer_name": (str(body["payer_name"])[:160] if body.get("payer_name") else None),
               "payer_account": (str(body["payer_account"])[:80] if body.get("payer_account") else None), "raw": body}
    except (KeyError, ValueError, TypeError, AssertionError, InvalidOperation, UnicodeDecodeError):
        raise AppException(422, "INVALID_PAYLOAD", "The event body is not a valid payment event", "ទិន្នន័យព្រឹត្តិការណ៍មិនត្រឹមត្រូវ")
    if out["type"] not in EVENT_TYPES:
        raise AppException(422, "INVALID_PAYLOAD", f"Unknown event type {out['type']}", "ប្រភេទព្រឹត្តិការណ៍មិនស្គាល់")
    if out["paid_at"].tzinfo is None:
        out["paid_at"] = out["paid_at"].replace(tzinfo=timezone.utc)
    return out


def local_date(dt: datetime) -> date:
    from app.core.config import get_settings
    from app.services.scheduler import local_tz
    return dt.astimezone(local_tz(get_settings().TZ)).date()


async def find_loan(db: AsyncSession, reference: Optional[str]) -> tuple[Optional[Loan], Optional[str]]:
    """(loan, reason-if-not-found). Account number first, then a customer code with exactly one active loan."""
    if not reference:
        return None, "NO_REFERENCE"
    ref = "".join(reference.split()).upper()
    loan = (await db.execute(select(Loan).where(func.upper(Loan.account_no) == ref))).scalar_one_or_none()
    if loan:
        return loan, None
    b = (await db.execute(select(Borrower).where(func.upper(Borrower.customer_code) == ref))).scalar_one_or_none()
    if b:
        loans = (await db.execute(select(Loan).where(Loan.borrower_id == b.id, Loan.status == "ACTIVE"))).scalars().all()
        if len(loans) == 1:
            return loans[0], None
        return None, "AMBIGUOUS" if loans else "LOAN_NOT_ACTIVE"
    return None, "NO_LOAN"


async def why_not(db: AsyncSession, gp: GatewayPayment, loan: Loan) -> Optional[str]:
    if loan.status != "ACTIVE":
        return "LOAN_NOT_ACTIVE"
    if loan.currency != gp.currency:
        return "CURRENCY_MISMATCH"
    if gp.amount <= 0 or (gp.currency == "KHR" and gp.amount != gp.amount.to_integral_value()):
        return "INVALID_AMOUNT"
    if (await get_period(db, gp.value_date)).status != "OPEN":
        return "PERIOD_CLOSED"
    dup = (await db.execute(select(Repayment).where(Repayment.external_reference == gp.transaction_id,
                                                    Repayment.status != "REVERSED"))).scalars().first()
    if dup:
        return "DUPLICATE_REFERENCE"
    return None


async def post(db: AsyncSession, gp: GatewayPayment, loan: Loan, provider: PaymentProvider, user, request, how: str) -> Repayment:
    """Record the repayment. Caller holds the loan lock (svc.loan_lock + svc.lock_loan) and commits."""
    from app.api.v1.repayments import after_payment
    ctx = await svc.load_ctx(db, loan, user.id)
    vd = gp.value_date
    if ctx.bal.activated_on and vd < ctx.bal.activated_on:
        vd = ctx.bal.activated_on
    today = date.today()
    await svc.bill_due(ctx, vd)
    await chg.recalc_penalties(ctx, vd, "Payment")
    await svc.apply_unapplied(ctx, vd)
    rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                    amount=q2(gp.amount), currency=loan.currency, method=provider.method, value_date=vd,
                    external_reference=gp.transaction_id, payer_name=gp.payer_name,
                    note=f"{provider.name} payment {gp.transaction_id}" + (f" ({gp.payer_account})" if gp.payer_account else ""),
                    status="COMPLETED", created_by=user.id)
    db.add(rep)
    await db.flush()
    await db.refresh(rep, attribute_names=["allocations"])
    await svc.apply_payment(ctx, rep)
    await db.flush()
    await after_payment(db, ctx, rep, today)
    rep.balances_after = svc.cache_view(ctx, today)
    gp.status, gp.match_method, gp.loan_id, gp.branch_id, gp.repayment_id = "POSTED", how, loan.id, loan.branch_id, rep.id
    gp.unmatched_reason = None
    gp.handled_by, gp.handled_at = user.id, datetime.now(timezone.utc)
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=_ip(request), endpoint=str(request.url.path),
                           action="GATEWAY_POST", entity_type="Repayment", entity_id=str(rep.id), old_values=None,
                           new_values={"receipt_no": rep.receipt_no, "loan": loan.account_no, "amount": str(rep.amount),
                                       "provider": provider.code, "transaction_id": gp.transaction_id, "match": how})
    return rep


def _ip(request) -> str:
    from app.core.deps import get_client_ip
    try:
        return get_client_ip(request)
    except Exception:  # synthetic requests
        return "gateway"
