"""Payment gateway integration (phase 7; no SRS detail, design documented in docs/TRACEABILITY.md and app/services/gateway.py).

Public: POST /gateway/webhooks/{code} (HMAC-signed, rate limited per IP). Staff: providers (manage), the payment queue
(view), manual match / return (process), settlement reconciliation (process), and a simulator for the TEST provider.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal, Optional
import json
import time
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.core.hardening import limit_by_ip, payment_limit
from app.models.auth import User
from app.models.gateway import GATEWAY_PAYMENT_TRANSITIONS, GatewayPayment, GatewaySettlement, PaymentProvider
from app.models.origination import Loan
from app.schemas.common import ok
from app.services import gateway as gw
from app.services import servicing as svc
from app.services.common import assert_transition, next_document_number, record_audit_log
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import q2

router = APIRouter(tags=["Payment gateway"])
ZERO = Decimal("0.00")


def _now():
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request), endpoint=str(request.url.path),
                           action=action, entity_type=entity, entity_id=str(entity_id), old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


def _prov(p: PaymentProvider) -> dict:
    return {"id": str(p.id), "code": p.code, "name": p.name, "method": p.method, "enabled": p.enabled, "auto_post": p.auto_post,
            "is_test": p.is_test, "last_event_at": p.last_event_at.isoformat() if p.last_event_at else None,
            "webhook_path": f"{get_settings().API_V1_PREFIX}/gateway/webhooks/{p.code}"}


def _gp(g: GatewayPayment, prov: dict, names: dict, loan: Optional[Loan] = None, user: Optional[CurrentUser] = None, receipt: Optional[str] = None) -> dict:
    acts = []
    if user and g.status == "UNMATCHED" and user.has_permission("gateway", "process"):
        acts = ["match", "return"]
    p = prov.get(g.provider_id)
    return {"id": str(g.id), "provider": p.code if p else None, "provider_name": p.name if p else None, "event_id": g.event_id,
            "transaction_id": g.transaction_id, "reference": g.reference, "amount": str(g.amount), "currency": g.currency,
            "paid_at": g.paid_at.isoformat(), "value_date": g.value_date.isoformat(), "payer_name": g.payer_name,
            "payer_account": g.payer_account, "status": g.status, "unmatched_reason": g.unmatched_reason, "match_method": g.match_method,
            "loan_id": str(g.loan_id) if g.loan_id else None, "account_no": loan.account_no if loan else None,
            "repayment_id": str(g.repayment_id) if g.repayment_id else None, "receipt_no": receipt,
            "handled_by": names.get(g.handled_by), "handled_at": g.handled_at.isoformat() if g.handled_at else None, "note": g.note,
            "settlement_id": str(g.settlement_id) if g.settlement_id else None, "received_at": g.created_at.isoformat() if g.created_at else None,
            "actions": acts}


async def _providers(db) -> dict:
    return {p.id: p for p in (await db.execute(select(PaymentProvider))).scalars().all()}


# ============================================================================ intake
async def receive(db: AsyncSession, provider: PaymentProvider, ev: dict, request: Request) -> dict:
    """Store the event and post it when it matches an active loan. Idempotent per event id and per transaction id."""
    prior = (await db.execute(select(GatewayPayment).where(GatewayPayment.provider_id == provider.id,
                                                           GatewayPayment.event_id == ev["event_id"]))).scalar_one_or_none()
    if prior:
        return {"received": True, "duplicate": True, "status": prior.status}
    provider.last_event_at = _now()
    vd = gw.local_date(ev["paid_at"])
    vd = min(vd, date.today())
    base = dict(provider_id=provider.id, event_id=ev["event_id"], transaction_id=ev["transaction_id"], reference=ev["reference"],
                amount=ev["amount"], currency=ev["currency"], paid_at=ev["paid_at"], value_date=vd, payer_name=ev["payer_name"],
                payer_account=ev["payer_account"], raw=ev["raw"])
    from app.api.v1.notifications import notify
    if ev["type"] == "payment.reversed":
        orig = (await db.execute(select(GatewayPayment).where(GatewayPayment.provider_id == provider.id,
                                                              GatewayPayment.transaction_id == ev["transaction_id"],
                                                              GatewayPayment.status.in_(("POSTED", "UNMATCHED"))))).scalars().first()
        db.add(GatewayPayment(**base, status="REVERSAL", note=f"Provider reversal of {ev['transaction_id']}"))
        if orig is not None:
            target = "PROVIDER_REVERSED" if orig.status == "POSTED" else "REFUNDED"
            assert_transition(GATEWAY_PAYMENT_TRANSITIONS, orig.status, target, "Gateway payment")
            orig.status, orig.note = target, f"Reversed by {provider.name} on {_now().date().isoformat()}"
            if target == "PROVIDER_REVERSED":
                await notify(db, title=f"{provider.name} reversed payment {orig.transaction_id}: reverse the repayment",
                             message="Request the reversal of the receipt from the repayment screen (FR-PAY-010).", severity="ERROR",
                             href="/gateway?tab=payments&status=PROVIDER_REVERSED", role_code="ACCT", entity_type="GatewayPayment", entity_id=str(orig.id))
        await db.commit()
        return {"received": True, "status": "REVERSAL", "original": orig.status if orig else None}
    twin = (await db.execute(select(GatewayPayment).where(GatewayPayment.provider_id == provider.id, GatewayPayment.status != "REVERSAL",
                                                          GatewayPayment.transaction_id == ev["transaction_id"]))).scalars().first()
    if twin:
        return {"received": True, "duplicate": True, "status": twin.status}
    gp = GatewayPayment(**base, status="UNMATCHED")
    db.add(gp)
    await db.flush()
    loan, reason = await gw.find_loan(db, gp.reference)
    receipt = None
    if loan is not None:
        gp.loan_id, gp.branch_id = loan.id, loan.branch_id
        system_user = None
        if provider.auto_post:
            from app.services.scheduler import run_as
            system_user = await run_as(db, get_settings().GATEWAY_RUN_AS)
        if not provider.auto_post or system_user is None:
            reason = "AUTO_POST_OFF"
        else:
            async with svc.loan_lock(loan.id):
                loan = await svc.lock_loan(db, loan.id)
                reason = await gw.why_not(db, gp, loan)
                if reason is None:
                    rep = await gw.post(db, gp, loan, provider, system_user, request, "AUTO")
                    receipt = rep.receipt_no
    if reason:
        gp.unmatched_reason = reason
        await notify(db, title=f"Unmatched {provider.name} payment {gp.amount} {gp.currency} ({reason})", severity="WARNING",
                     href="/gateway?tab=payments", role_code="ACCT", entity_type="GatewayPayment", entity_id=str(gp.id))
    await db.commit()
    return {"received": True, "status": gp.status, "receipt_no": receipt, "unmatched_reason": gp.unmatched_reason}


@router.post("/gateway/webhooks/{code}", dependencies=[Depends(limit_by_ip("gateway", "GATEWAY_RATE_PER_MIN", 60))])
async def webhook(code: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Public endpoint for providers; authenticated by the HMAC signature (no user session)."""
    provider = (await db.execute(select(PaymentProvider).where(PaymentProvider.code == code.upper()))).scalar_one_or_none()
    if provider is None or not provider.enabled:
        raise not_found("Payment provider")
    raw = await request.body()
    if len(raw) > 64_000:
        raise unprocessable("INVALID_PAYLOAD", "Event body too large", "ទិន្នន័យធំពេក")
    gw.verify(provider, request.headers.get("x-lms-timestamp"), request.headers.get("x-lms-signature"), raw)
    return ok(await receive(db, provider, gw.parse(raw), request))


# ============================================================================ providers
@router.get("/gateway/providers")
async def list_providers(current_user: CurrentUser = Depends(require_permission("gateway", "view")), db: AsyncSession = Depends(get_db)):
    return ok([_prov(p) for p in (await db.execute(select(PaymentProvider).order_by(PaymentProvider.code))).scalars().all()])


class ProviderIn(BaseModel):
    code: str = Field(..., pattern=r"^[A-Za-z0-9_]{2,20}$")
    name: str = Field(..., min_length=2, max_length=120)
    method: Literal["WALLET", "BANK_TRANSFER"] = "WALLET"
    auto_post: bool = True
    is_test: bool = False


@router.post("/gateway/providers", status_code=201)
async def create_provider(payload: ProviderIn, request: Request, current_user: CurrentUser = Depends(require_permission("gateway", "manage")),
                          db: AsyncSession = Depends(get_db)):
    code = payload.code.upper()
    if (await db.execute(select(PaymentProvider).where(PaymentProvider.code == code))).scalar_one_or_none():
        raise conflict("DUPLICATE_CODE", f"Provider {code} already exists", "លេខកូដនេះមានរួច")
    secret = gw.new_secret()
    p = PaymentProvider(code=code, name=payload.name, method=payload.method, auto_post=payload.auto_post, is_test=payload.is_test,
                        secret_enc=crypto.encrypt(secret), created_by=current_user.id)
    db.add(p)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "PaymentProvider", p.id, None, {k: v for k, v in _prov(p).items() if k != "id"})
    await db.commit()
    return ok({**_prov(p), "secret": secret})  # shown once


class ProviderPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    method: Optional[Literal["WALLET", "BANK_TRANSFER"]] = None
    enabled: Optional[bool] = None
    auto_post: Optional[bool] = None


@router.patch("/gateway/providers/{pid}")
async def update_provider(pid: uuid.UUID, payload: ProviderPatch, request: Request,
                          current_user: CurrentUser = Depends(require_permission("gateway", "manage")), db: AsyncSession = Depends(get_db)):
    p = (await db.execute(select(PaymentProvider).where(PaymentProvider.id == pid))).scalar_one_or_none()
    if not p:
        raise not_found("Payment provider")
    old = _prov(p)
    for k, v in payload.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    await _audit(db, request, current_user, "UPDATE", "PaymentProvider", p.id, old, _prov(p))
    await db.commit()
    return ok(_prov(p))


@router.post("/gateway/providers/{pid}/rotate-secret")
async def rotate_secret(pid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("gateway", "manage")),
                        db: AsyncSession = Depends(get_db)):
    p = (await db.execute(select(PaymentProvider).where(PaymentProvider.id == pid))).scalar_one_or_none()
    if not p:
        raise not_found("Payment provider")
    secret = gw.new_secret()
    p.secret_enc = crypto.encrypt(secret)
    await _audit(db, request, current_user, "ROTATE_SECRET", "PaymentProvider", p.id, None, {"code": p.code})
    await db.commit()
    return ok({**_prov(p), "secret": secret})


class SimulateIn(BaseModel):
    reference: str = Field(..., min_length=1, max_length=80)
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    currency: Literal["USD", "KHR"] = "USD"
    payer_name: Optional[str] = Field(None, max_length=160)
    type: Literal["payment.succeeded", "payment.reversed"] = "payment.succeeded"
    transaction_id: Optional[str] = Field(None, max_length=80)


@router.post("/gateway/providers/{pid}/simulate")
async def simulate(pid: uuid.UUID, payload: SimulateIn, request: Request,
                   current_user: CurrentUser = Depends(require_permission("gateway", "create")), db: AsyncSession = Depends(get_db)):
    """TEST provider only, never in production: builds a signed event and runs it through the same intake as the webhook."""
    p = (await db.execute(select(PaymentProvider).where(PaymentProvider.id == pid))).scalar_one_or_none()
    if not p:
        raise not_found("Payment provider")
    if not p.is_test or get_settings().is_production:
        raise AppException(403, "TEST_PROVIDER_ONLY", "Payments can be simulated only with a test provider outside production",
                           "អាចសាកល្បងបានតែជាមួយអ្នកផ្ដល់សេវាសាកល្បង")
    if not p.enabled:
        raise conflict("PROVIDER_DISABLED", "The provider is switched off", "អ្នកផ្ដល់សេវាត្រូវបានបិទ")
    body = {"event_id": f"sim-{uuid.uuid4().hex[:16]}", "type": payload.type,
            "transaction_id": payload.transaction_id or f"SIM{int(time.time() * 1000)}", "reference": payload.reference,
            "amount": str(payload.amount), "currency": payload.currency, "paid_at": _now().isoformat(),
            "payer_name": payload.payer_name or "Test payer"}
    raw = json.dumps(body).encode()
    ts = str(int(time.time()))
    gw.verify(p, ts, gw.sign(crypto.decrypt(p.secret_enc), ts, raw), raw)  # exercise the real signature check
    await _audit(db, request, current_user, "SIMULATE", "PaymentProvider", p.id, None, body)
    out = await receive(db, p, gw.parse(raw), request)
    return ok({**out, "event": body})


# ============================================================================ payment queue
@router.get("/gateway/summary")
async def summary(current_user: CurrentUser = Depends(require_permission("gateway", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(GatewayPayment.status, GatewayPayment.currency, func.count(), func.coalesce(func.sum(GatewayPayment.amount), 0)).group_by(
        GatewayPayment.status, GatewayPayment.currency)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(or_(GatewayPayment.branch_id == scope, GatewayPayment.branch_id.is_(None)))
    return ok([{"status": s, "currency": c, "count": n, "amount": str(q2(Decimal(str(a))))} for s, c, n, a in (await db.execute(stmt)).all()])


@router.get("/gateway/payments")
async def list_payments(status: Optional[str] = None, provider: Optional[str] = None, q: Optional[str] = None,
                        current_user: CurrentUser = Depends(require_permission("gateway", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(GatewayPayment, Loan).outerjoin(Loan, Loan.id == GatewayPayment.loan_id).order_by(GatewayPayment.created_at.desc()).limit(500)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(or_(GatewayPayment.branch_id == scope, GatewayPayment.branch_id.is_(None)))
    if status:
        stmt = stmt.where(GatewayPayment.status.in_(status.split(",")))
    provs = await _providers(db)
    if provider:
        stmt = stmt.where(GatewayPayment.provider_id.in_([p.id for p in provs.values() if p.code == provider.upper()]))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(GatewayPayment.transaction_id.ilike(like), GatewayPayment.reference.ilike(like), GatewayPayment.payer_name.ilike(like)))
    rows = (await db.execute(stmt)).all()
    from app.models.ledger import Repayment
    rids = [g.repayment_id for g, _ in rows if g.repayment_id]
    receipts = dict((await db.execute(select(Repayment.id, Repayment.receipt_no).where(Repayment.id.in_(rids)))).all()) if rids else {}
    names = await _names(db)
    return ok([_gp(g, provs, names, l, current_user, receipts.get(g.repayment_id)) for g, l in rows])


async def _payment(db, gid: uuid.UUID, user: CurrentUser) -> GatewayPayment:
    g = (await db.execute(select(GatewayPayment).where(GatewayPayment.id == gid))).scalar_one_or_none()
    scope = branch_scope(user)
    if not g or (scope is not None and g.branch_id not in (None, scope)):
        raise not_found("Gateway payment")
    return g


class MatchIn(BaseModel):
    loan_id: uuid.UUID
    note: Optional[str] = Field(None, max_length=500)


@router.post("/gateway/payments/{gid}/match", dependencies=[Depends(payment_limit)])
async def match(gid: uuid.UUID, payload: MatchIn, request: Request, current_user: CurrentUser = Depends(require_permission("gateway", "process")),
                db: AsyncSession = Depends(get_db)):
    """Post an unmatched payment to the loan chosen by staff (the payer's reference was missing or wrong)."""
    body = {"gateway_payment_id": str(gid), **payload.model_dump(mode="json")}
    async with svc.loan_lock(payload.loan_id):
        stored = await idem_lookup(db, request, current_user, "gateway.match", body)
        if stored is not None:
            return stored
        g = await _payment(db, gid, current_user)
        assert_transition(GATEWAY_PAYMENT_TRANSITIONS, g.status, "POSTED", "Gateway payment")
        loan = (await db.execute(select(Loan).where(Loan.id == payload.loan_id))).scalar_one_or_none()
        scope = branch_scope(current_user)
        if not loan or (scope is not None and loan.branch_id != scope):
            raise not_found("Loan")
        loan = await svc.lock_loan(db, loan.id)
        reason = await gw.why_not(db, g, loan)
        if reason:
            raise conflict(reason, f"The payment cannot be posted to {loan.account_no}: {reason}", "មិនអាចកត់ត្រាការបង់នេះទៅកម្ចីនេះបាន")
        prov = (await db.execute(select(PaymentProvider).where(PaymentProvider.id == g.provider_id))).scalar_one()
        rep = await gw.post(db, g, loan, prov, current_user, request, "MANUAL")
        g.note = payload.note
        await _audit(db, request, current_user, "MATCH", "GatewayPayment", g.id, {"status": "UNMATCHED"},
                     {"status": "POSTED", "loan": loan.account_no, "receipt_no": rep.receipt_no}, payload.note)
        resp = ok(_gp(g, await _providers(db), await _names(db), loan, current_user, rep.receipt_no))
        await idem_save(db, request, current_user, "gateway.match", body, resp)
        await db.commit()
        return resp


class ReturnIn(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


@router.post("/gateway/payments/{gid}/return")
async def mark_returned(gid: uuid.UUID, payload: ReturnIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("gateway", "process")), db: AsyncSession = Depends(get_db)):
    """The money goes back to the payer through the provider; nothing is posted to a loan."""
    g = await _payment(db, gid, current_user)
    assert_transition(GATEWAY_PAYMENT_TRANSITIONS, g.status, "REFUNDED", "Gateway payment")
    g.status, g.note, g.handled_by, g.handled_at = "REFUNDED", payload.reason, current_user.id, _now()
    await _audit(db, request, current_user, "RETURN", "GatewayPayment", g.id, {"status": "UNMATCHED"}, {"status": "REFUNDED"}, payload.reason)
    await db.commit()
    return ok({"id": str(g.id), "status": g.status})


# ============================================================================ settlement reconciliation
class LineIn(BaseModel):
    transaction_id: str = Field(..., min_length=1, max_length=80)
    amount: Decimal = Field(..., max_digits=18, decimal_places=2)


class SettlementIn(BaseModel):
    provider_id: uuid.UUID
    settlement_date: date
    statement_reference: str = Field(..., min_length=2, max_length=80)
    currency: Literal["USD", "KHR"] = "USD"
    fees: Decimal = Field(Decimal("0"), ge=0, max_digits=18, decimal_places=2)
    lines: list[LineIn] = Field(..., min_length=1, max_length=5000)
    note: Optional[str] = Field(None, max_length=1000)


def _st(s: GatewaySettlement, prov: dict, names: dict) -> dict:
    p = prov.get(s.provider_id)
    return {"id": str(s.id), "number": s.number, "provider": p.code if p else None, "settlement_date": s.settlement_date.isoformat(),
            "statement_reference": s.statement_reference, "currency": s.currency, "gross": str(s.gross), "fees": str(s.fees), "net": str(s.net),
            "system_total": str(s.system_total), "matched": s.matched, "lines": len(s.lines), "missing_in_statement": s.missing_in_statement,
            "missing_in_system": s.missing_in_system, "amount_differences": s.amount_differences, "status": s.status, "note": s.note,
            "reconciled_by": names.get(s.created_by), "at": s.created_at.isoformat() if s.created_at else None}


@router.post("/gateway/settlements", status_code=201)
async def reconcile(payload: SettlementIn, request: Request, current_user: CurrentUser = Depends(require_permission("gateway", "process")),
                    db: AsyncSession = Depends(get_db)):
    """Compare the provider's statement for a day with the payments received from it that day (any status but reversals)."""
    prov = (await db.execute(select(PaymentProvider).where(PaymentProvider.id == payload.provider_id))).scalar_one_or_none()
    if not prov:
        raise not_found("Payment provider")
    ids = [l.transaction_id for l in payload.lines]
    if len(set(ids)) != len(ids):
        raise unprocessable("VALIDATION_FAILED", "A transaction appears twice in the statement", "ប្រតិបត្តិការលេចឡើងពីរដង")
    received = (await db.execute(select(GatewayPayment).where(
        GatewayPayment.provider_id == prov.id, GatewayPayment.value_date == payload.settlement_date,
        GatewayPayment.currency == payload.currency, GatewayPayment.status != "REVERSAL"))).scalars().all()
    by_tx = {g.transaction_id: g for g in received}
    stmt_lines = {l.transaction_id: q2(l.amount) for l in payload.lines}
    # transactions in the statement but received on another day still count as known
    others = {g.transaction_id: g for g in (await db.execute(select(GatewayPayment).where(
        GatewayPayment.provider_id == prov.id, GatewayPayment.transaction_id.in_([t for t in stmt_lines if t not in by_tx]),
        GatewayPayment.status != "REVERSAL"))).scalars().all()} if any(t not in by_tx for t in stmt_lines) else {}
    matched, missing_sys, diffs = [], [], []
    for tx, amt in stmt_lines.items():
        g = by_tx.get(tx) or others.get(tx)
        if g is None:
            missing_sys.append({"transaction_id": tx, "amount": str(amt)})
        elif q2(g.amount) != amt:
            diffs.append({"transaction_id": tx, "statement": str(amt), "system": str(q2(g.amount)), "status": g.status})
        else:
            matched.append(g)
    missing_stmt = [{"transaction_id": g.transaction_id, "amount": str(g.amount), "status": g.status}
                    for g in received if g.transaction_id not in stmt_lines]
    gross = q2(sum(stmt_lines.values(), ZERO))
    s = GatewaySettlement(number=await next_document_number(db, "GATEWAY_SETTLEMENT", "GST"), provider_id=prov.id,
                          settlement_date=payload.settlement_date, statement_reference=payload.statement_reference, currency=payload.currency,
                          lines=[{"transaction_id": k, "amount": str(v)} for k, v in stmt_lines.items()], gross=gross, fees=q2(payload.fees),
                          net=q2(gross - payload.fees), system_total=q2(sum((g.amount for g in received), ZERO)), matched=len(matched),
                          missing_in_statement=missing_stmt, missing_in_system=missing_sys, amount_differences=diffs,
                          status="MATCHED" if not (missing_stmt or missing_sys or diffs) else "DIFFERENCES", note=payload.note,
                          created_by=current_user.id)
    db.add(s)
    await db.flush()
    for g in matched:
        g.settlement_id = s.id
    await _audit(db, request, current_user, "RECONCILE", "GatewaySettlement", s.id, None,
                 {"provider": prov.code, "date": payload.settlement_date.isoformat(), "status": s.status, "matched": len(matched),
                  "missing_in_statement": len(missing_stmt), "missing_in_system": len(missing_sys), "differences": len(diffs)})
    if s.status != "MATCHED":
        from app.api.v1.notifications import notify
        await notify(db, title=f"{prov.name} settlement {payload.settlement_date.isoformat()}: differences found", severity="WARNING",
                     href="/gateway?tab=settlements", role_code="ACCT", entity_type="GatewaySettlement", entity_id=str(s.id))
    await db.commit()
    return ok(_st(s, await _providers(db), await _names(db)))


@router.get("/gateway/settlements")
async def list_settlements(current_user: CurrentUser = Depends(require_permission("gateway", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(GatewaySettlement).order_by(GatewaySettlement.settlement_date.desc(), GatewaySettlement.created_at.desc()).limit(200))).scalars().all()
    provs, names = await _providers(db), await _names(db)
    return ok([_st(s, provs, names) for s in rows])
