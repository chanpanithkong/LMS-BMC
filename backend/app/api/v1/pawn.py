"""PWN — pawn-backed loans (§6.23, WF-14, FR-PWN-001..007, BR-PWN-001, AT-PWN-01). Phase 7.

Inspection (CLTOFF) -> valuation approval (BRMGR, another user) -> ticket issued and cash paid out (CASHIER; seal and vault
location, dual control) -> extension on payment of interest and fees (product rules) or redemption after full payment and
an identity check (pledger or authorised person, acknowledgement recorded). Unredeemed after maturity + grace: notice ->
holding period -> disposal request -> approval -> sale; proceeds applied to the loan, a surplus is held for the pledger
(unapplied credit, refundable), a deficit stays owed. The module is off until the Owner enables it (FR-ORG-009, D-20);
disposal also needs the legal process confirmed in settings (V-04): extra.pawn.legal_process_verified.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import crypto
from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.core.hardening import payment_limit
from app.models.auth import User
from app.models.borrowers import Borrower
from app.models.collateral import COLLATERAL_TRANSITIONS, CollateralAsset, CollateralLink, CollateralMovement, CollateralValuation
from app.models.ledger import Disbursement, Repayment
from app.models.origination import Loan, LoanApplication
from app.models.pawn import (DISPOSAL_TRANSITIONS, INSPECTION_TRANSITIONS, ITEM_CATEGORIES, TICKET_TRANSITIONS, PawnDisposal,
                             PawnIncident, PawnInspection, PawnTicket, PawnVaultCount)
from app.models.products import LoanProduct, LoanProductVersion
from app.schemas.common import ok
from app.services import lifecycle as lc
from app.services import origination as osvc
from app.services import servicing as svc
from app.services.common import (assert_not_self_approval, assert_transition, get_system_settings, next_document_number,
                                 record_audit_log)
from app.services.idempotency import idem_lookup, idem_save
from app.services.posting import cr, dr, q2

router = APIRouter(tags=["Pawn"])
ZERO = Decimal("0.00")
OPEN_TICKET = ("ACTIVE", "NOTICE_SENT", "DISPOSAL_PENDING", "DISPOSAL_APPROVED")
Method = Literal["CASH", "BANK_TRANSFER", "WALLET"]


def _now():
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


# ----------------------------------------------------------------------------- module switch and rules
async def module_enabled(db: AsyncSession) -> bool:
    s = await get_system_settings(db)
    return bool(((s.extra or {}).get("features") or {}).get("pawn", False))


async def pawn_enabled(db: AsyncSession = Depends(get_db)) -> None:
    """FR-ORG-009 / D-20: off by default; the Owner switches it on in Settings → Modules."""
    if not await module_enabled(db):
        raise conflict("MODULE_DISABLED", "The pawn module is not enabled for this company", "ម៉ូឌុលបញ្ចាំមិនទាន់បើកដំណើរការ")


async def legal_verified(db: AsyncSession) -> bool:
    s = await get_system_settings(db)
    return bool(((s.extra or {}).get("pawn") or {}).get("legal_process_verified", False))


def rules(v: LoanProductVersion) -> dict:
    c, r, d = v.collateral or {}, v.rescheduling or {}, ((v.delinquency or {}).get("pawn") or {})
    return {"ltv_pct": Decimal(str(c.get("ltv_pct") or "70")), "max_extensions": int(r.get("max_times") or 0),
            "extension_fee_pct": Decimal(str(r.get("extension_fee_pct") or "0")), "grace_days": int(d.get("grace_days") or 30),
            "notice_days": int(d.get("notice_days") or 7), "holding_days": int(d.get("holding_days") or 30)}


async def _product(db, product_id: Optional[uuid.UUID] = None) -> LoanProduct:
    stmt = select(LoanProduct).options(selectinload(LoanProduct.versions)).where(LoanProduct.product_type == "PAWN_BACKED",
                                                                                LoanProduct.status == "ACTIVE")
    if product_id:
        stmt = stmt.where(LoanProduct.id == product_id)
    p = (await db.execute(stmt.order_by(LoanProduct.code))).scalars().first()
    if not p:
        raise unprocessable("VALIDATION_FAILED", "No active pawn product", "គ្មានផលិតផលបញ្ចាំសកម្ម")
    return p


def _version(p: LoanProduct, on: date) -> LoanProductVersion:
    from app.api.v1.products import current_version
    v = current_version(p, on)
    if not v:
        raise unprocessable("VALIDATION_FAILED", "The pawn product has no version in force", "ផលិតផលបញ្ចាំគ្មានកំណែកំពុងអនុវត្ត")
    return v


def _move(a: CollateralAsset, to: str) -> None:
    assert_transition(COLLATERAL_TRANSITIONS, a.status, to, "Item")
    a.status = to


async def _second_custodian(db, user: CurrentUser, second_id: uuid.UUID) -> User:
    """FR-PWN-003 dual control: every vault movement names a second, different, active member of staff."""
    if second_id == user.id:
        raise conflict("DUAL_CONTROL_REQUIRED", "A second, different person must witness vault access", "ត្រូវការបុគ្គលទីពីរផ្សេងពីអ្នក")
    u = (await db.execute(select(User).where(User.id == second_id, User.is_active.is_(True)))).scalar_one_or_none()
    if not u:
        raise unprocessable("VALIDATION_FAILED", "The second custodian is not an active user", "អ្នកថែរក្សាទីពីរមិនត្រឹមត្រូវ")
    return u


def _active(loan: Loan) -> None:
    if loan.status != "ACTIVE":
        raise conflict("INVALID_STATE", f"The loan is {loan.status}", "កម្ចីមិនស្ថិតក្នុងស្ថានភាពសកម្ម")


def _id_hash(v: str) -> str:
    return crypto.search_hash(crypto.normalise_id(v))


# ----------------------------------------------------------------------------- serialisers
def _insp(i: PawnInspection, names: dict, b: Optional[Borrower] = None, user: Optional[CurrentUser] = None) -> dict:
    acts = []
    if user:
        if i.status == "INSPECTED" and user.has_permission("pawn", "approve") and i.created_by != user.id:
            acts += ["value", "reject"]
        if i.status == "VALUED" and user.has_permission("pawn", "process"):
            acts.append("issue_ticket")
    return {"id": str(i.id), "number": i.number, "borrower_id": str(i.borrower_id), "borrower_name": b.name_en if b else None,
            "borrower_name_km": b.name_km if b else None, "currency": i.currency, "status": i.status, "items": i.items,
            "notes": i.notes, "proposed_total": str(i.proposed_total),
            "approved_total": str(i.approved_total) if i.approved_total is not None else None,
            "inspector": names.get(i.created_by), "valued_by": names.get(i.valued_by), "valuation_note": i.valuation_note,
            "created_at": i.created_at.isoformat() if i.created_at else None, "actions": acts}


def _tk(t: PawnTicket, names: dict, loan: Optional[Loan] = None, b: Optional[Borrower] = None, extra: Optional[dict] = None) -> dict:
    today = date.today()
    return {"id": str(t.id), "number": t.number, "loan_id": str(t.loan_id), "account_no": loan.account_no if loan else None,
            "loan_status": loan.status if loan else None, "borrower_id": str(t.borrower_id), "borrower_name": b.name_en if b else None,
            "borrower_name_km": b.name_km if b else None, "status": t.status, "principal": str(t.principal), "currency": t.currency,
            "appraised_value": str(t.appraised_value), "ltv_pct": str(t.ltv_pct), "issue_date": t.issue_date.isoformat(),
            "maturity_date": t.maturity_date.isoformat(), "overdue_days": max(0, (today - t.maturity_date).days),
            "extensions": t.extensions, "seal_no": t.seal_no, "vault_location": t.vault_location,
            "authorised_persons": [{k: v for k, v in p.items() if k != "id_hash"} for p in t.authorised_persons],
            "notice_sent_on": t.notice_sent_on.isoformat() if t.notice_sent_on else None, "notice_channel": t.notice_channel,
            "holding_until": t.holding_until.isoformat() if t.holding_until else None, "redemption": t.redemption,
            "history": t.history, "issued_by": names.get(t.created_by), **(extra or {})}


async def _ticket(db, tid: uuid.UUID, user: CurrentUser) -> PawnTicket:
    t = (await db.execute(select(PawnTicket).where(PawnTicket.id == tid))).scalar_one_or_none()
    if not t:
        raise not_found("Pawn ticket")
    ensure_in_scope(user, t.branch_id, "Pawn ticket")
    return t


async def _items(db, t: PawnTicket) -> list[CollateralAsset]:
    insp = (await db.execute(select(PawnInspection).where(PawnInspection.id == t.inspection_id))).scalar_one()
    ids = [uuid.UUID(x["asset_id"]) for x in insp.items]
    return list((await db.execute(select(CollateralAsset).where(CollateralAsset.id.in_(ids)).order_by(CollateralAsset.code))).scalars().all())


def _item_out(a: CollateralAsset, insp_item: Optional[dict] = None) -> dict:
    return {"asset_id": str(a.id), "code": a.code, "category": a.collateral_type, "description": a.description,
            "identifier": a.identifier, "status": a.status, "location": a.location,
            "value": str(a.current_value) if a.current_value is not None else None, **({k: insp_item.get(k) for k in
            ("serial", "weight_g", "purity", "condition")} if insp_item else {})}


async def _detail(db, t: PawnTicket, user: CurrentUser) -> dict:
    loan = (await db.execute(select(Loan).where(Loan.id == t.loan_id))).scalar_one()
    b = (await db.execute(select(Borrower).where(Borrower.id == t.borrower_id))).scalar_one()
    insp = (await db.execute(select(PawnInspection).where(PawnInspection.id == t.inspection_id))).scalar_one()
    by_asset = {x["asset_id"]: x for x in insp.items}
    items = [_item_out(a, by_asset.get(str(a.id))) for a in await _items(db, t)]
    ctx = await svc.load_ctx(db, loan, user.id)
    owing = str(q2(sum((getattr(ctx.bal, f) for f in lc.OWED), ZERO) - ctx.bal.unapplied))
    disposals = (await db.execute(select(PawnDisposal).where(PawnDisposal.ticket_id == t.id).order_by(PawnDisposal.created_at))).scalars().all()
    names = await _names(db)
    acts = []
    if t.status in OPEN_TICKET and t.status != "DISPOSAL_APPROVED" and user.has_permission("pawn", "process"):
        acts += ["redeem"]
        if t.status in ("ACTIVE", "NOTICE_SENT"):
            acts.append("extend")
    if t.status == "ACTIVE" and user.has_permission("pawn", "approve") and date.today() > t.maturity_date:
        acts.append("notice")
    if t.status == "NOTICE_SENT" and user.has_permission("pawn", "update"):
        acts.append("dispose")
    return _tk(t, names, loan, b, {"items": items, "owing": owing, "accrued_to": ctx.bal.accrued_to.isoformat() if ctx.bal.accrued_to else None,
                                   "disposals": [_dsp(d, names, user) for d in disposals], "actions": acts})


def _dsp(d: PawnDisposal, names: dict, user: Optional[CurrentUser] = None) -> dict:
    acts = []
    if user:
        if d.status == "PENDING_APPROVAL" and user.has_permission("pawn", "approve") and d.created_by != user.id:
            acts += ["approve", "reject"]
        if d.status == "APPROVED" and user.has_permission("pawn", "process"):
            acts.append("sell")
    return {"id": str(d.id), "number": d.number, "ticket_id": str(d.ticket_id), "status": d.status, "reason": d.reason,
            "outstanding_at_request": str(d.outstanding_at_request),
            "minimum_price": str(d.minimum_price) if d.minimum_price is not None else None, "requested_by": names.get(d.created_by),
            "decided_by": names.get(d.decided_by), "decision_note": d.decision_note,
            "sale_amount": str(d.sale_amount) if d.sale_amount is not None else None,
            "sale_date": d.sale_date.isoformat() if d.sale_date else None, "buyer": d.buyer,
            "surplus": str(d.surplus) if d.surplus is not None else None, "deficit": str(d.deficit) if d.deficit is not None else None,
            "actions": acts}


# ============================================================================ status and rules
@router.get("/pawn/config")
async def pawn_config(current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    enabled = await module_enabled(db)
    products = (await db.execute(select(LoanProduct).options(selectinload(LoanProduct.versions))
                                 .where(LoanProduct.product_type == "PAWN_BACKED", LoanProduct.status == "ACTIVE"))).scalars().all()
    out = []
    for p in products:
        try:
            v = _version(p, date.today())
        except AppException:
            continue
        r = rules(v)
        out.append({"id": str(p.id), "code": p.code, "name_en": p.name_en, "name_km": p.name_km, "rate": str(v.default_rate),
                    "rate_unit": v.rate_unit, "min_term": v.min_term, "max_term": v.max_term, "limits": v.limits,
                    **{k: str(x) for k, x in r.items()}})
    return ok({"enabled": enabled, "legal_process_verified": await legal_verified(db), "categories": list(ITEM_CATEGORIES),
               "products": out})


# ============================================================================ FR-PWN-001 inspection and valuation
class ItemIn(BaseModel):
    category: Literal["JEWELLERY", "ELECTRONICS", "MOTORCYCLE", "VEHICLE", "EQUIPMENT", "OTHER"]
    description: str = Field(..., min_length=3, max_length=500)
    serial: Optional[str] = Field(None, max_length=80)
    weight_g: Optional[Decimal] = Field(None, gt=0, max_digits=10, decimal_places=3)
    purity: Optional[str] = Field(None, max_length=30)  # e.g. 18K, 96 %
    condition: str = Field(..., min_length=2, max_length=200)
    photo_document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    proposed_value: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)


class InspectionIn(BaseModel):
    borrower_id: uuid.UUID
    product_id: Optional[uuid.UUID] = None
    currency: Literal["USD", "KHR"] = "USD"
    items: list[ItemIn] = Field(..., min_length=1, max_length=20)
    notes: Optional[str] = Field(None, max_length=2000)


@router.post("/pawn/inspections", status_code=201, dependencies=[Depends(pawn_enabled)])
async def create_inspection(payload: InspectionIn, request: Request, current_user: CurrentUser = Depends(require_permission("pawn", "create")),
                            db: AsyncSession = Depends(get_db)):
    b = (await db.execute(select(Borrower).where(Borrower.id == payload.borrower_id))).scalar_one_or_none()
    if not b:
        raise not_found("Borrower")
    ensure_in_scope(current_user, b.branch_id, "Borrower")
    if b.status in ("BLACKLISTED", "DECEASED", "INACTIVE"):
        raise conflict("BORROWER_NOT_ELIGIBLE", f"The borrower is {b.status}", "អ្នកខ្ចីមិនមានសិទ្ធិ")
    if payload.currency == "KHR" and any(x.proposed_value != x.proposed_value.to_integral_value() for x in payload.items):
        raise unprocessable("VALIDATION_FAILED", "KHR amounts have no decimals", "ប្រាក់រៀលមិនមានខ្ទង់ទសភាគ")
    product = await _product(db, payload.product_id)
    insp = PawnInspection(number=await next_document_number(db, "PAWN_INSPECTION", "PIN"), borrower_id=b.id, branch_id=b.branch_id,
                          product_id=product.id, currency=payload.currency, status="INSPECTED", notes=payload.notes,
                          proposed_total=q2(sum((x.proposed_value for x in payload.items), ZERO)), created_by=current_user.id)
    rows = []
    for x in payload.items:
        code_ = await next_document_number(db, "COLLATERAL", "CL", with_year=False)
        if x.serial and (await db.execute(select(CollateralAsset).where(CollateralAsset.collateral_type == x.category,
                                                                        CollateralAsset.identifier == x.serial.strip(),
                                                                        CollateralAsset.status.not_in(("RELEASED", "DISPOSED"))))).scalars().first():
            raise conflict("COLLATERAL_IN_USE", f"An item with serial {x.serial} is already registered and not released", "ទ្រព្យនេះកំពុងប្រើ")
        ident = (x.serial.strip() if x.serial else code_)
        if x.serial:  # a released item may come back: keep identifiers unique by suffixing the asset code
            if (await db.execute(select(CollateralAsset).where(CollateralAsset.collateral_type == x.category,
                                                               CollateralAsset.identifier == ident))).scalars().first():
                ident = f"{ident} ({code_})"
        a = CollateralAsset(code=code_, collateral_type=x.category,
                            identifier=ident[:80], description=x.description, owner_name=b.name_en, owner_borrower_id=b.id,
                            branch_id=b.branch_id, location="Inspection counter", status="REGISTERED", created_by=current_user.id)
        db.add(a)
        await db.flush()
        rows.append({"asset_id": str(a.id), "code": a.code, "category": x.category, "description": x.description, "serial": x.serial,
                     "weight_g": str(x.weight_g) if x.weight_g is not None else None, "purity": x.purity, "condition": x.condition,
                     "photo_document_ids": [str(d) for d in x.photo_document_ids], "proposed_value": str(x.proposed_value),
                     "approved_value": None})
    insp.items = rows
    db.add(insp)
    await db.flush()
    await _audit(db, request, current_user, "INSPECT", "PawnInspection", insp.id, None,
                 {"number": insp.number, "items": len(rows), "proposed_total": str(insp.proposed_total)})
    from app.api.v1.notifications import notify
    await notify(db, title=f"Pawn valuation {insp.number} waiting for approval", severity="INFO", href="/pawn",
                 role_code="BRMGR", entity_type="PawnInspection", entity_id=str(insp.id))
    await db.commit()
    return ok(_insp(insp, await _names(db), b, current_user))


@router.get("/pawn/inspections")
async def list_inspections(status: Optional[str] = None, current_user: CurrentUser = Depends(require_permission("pawn", "view")),
                           db: AsyncSession = Depends(get_db)):
    stmt = select(PawnInspection, Borrower).join(Borrower, Borrower.id == PawnInspection.borrower_id).order_by(PawnInspection.created_at.desc()).limit(300)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(PawnInspection.branch_id == scope)
    if status:
        stmt = stmt.where(PawnInspection.status.in_(status.split(",")))
    names = await _names(db)
    return ok([_insp(i, names, b, current_user) for i, b in (await db.execute(stmt)).all()])


async def _inspection(db, iid, user) -> PawnInspection:
    i = (await db.execute(select(PawnInspection).where(PawnInspection.id == iid))).scalar_one_or_none()
    if not i:
        raise not_found("Pawn inspection")
    ensure_in_scope(user, i.branch_id, "Pawn inspection")
    return i


class ValueIn(BaseModel):
    values: dict[str, Decimal]  # asset_id -> approved value
    note: Optional[str] = Field(None, max_length=1000)


@router.post("/pawn/inspections/{iid}/valuation", dependencies=[Depends(pawn_enabled)])
async def approve_valuation(iid: uuid.UUID, payload: ValueIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("pawn", "approve")), db: AsyncSession = Depends(get_db)):
    """BRMGR approves the valuation of each item; never the inspector (segregation of duties)."""
    i = await _inspection(db, iid, current_user)
    assert_transition(INSPECTION_TRANSITIONS, i.status, "VALUED", "Pawn inspection")
    assert_not_self_approval(i.created_by, current_user.id)
    items, total = [], ZERO
    for x in i.items:
        v = payload.values.get(x["asset_id"])
        if v is None or v <= 0:
            raise unprocessable("VALIDATION_FAILED", f"Give an approved value for item {x['code']}", "សូមបញ្ចូលតម្លៃ",
                                [{"field": x["asset_id"], "code": "REQUIRED"}])
        v = q2(v)
        a = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == uuid.UUID(x["asset_id"])))).scalar_one()
        a.current_value, a.currency, a.valued_on = v, i.currency, date.today()
        _move(a, "ACCEPTED")
        db.add(CollateralValuation(asset_id=a.id, value=v, currency=i.currency, valuation_date=date.today(),
                                   method="WEIGHT_PURITY" if x["category"] == "JEWELLERY" else "MARKET_COMPARISON",
                                   valuer=current_user.username, note=f"Pawn valuation {i.number}", created_by=current_user.id))
        items.append({**x, "approved_value": str(v)})
        total += v
    i.items, i.approved_total, i.status = items, q2(total), "VALUED"
    i.valued_by, i.valued_at, i.valuation_note = current_user.id, _now(), payload.note
    await _audit(db, request, current_user, "APPROVE_VALUATION", "PawnInspection", i.id, {"status": "INSPECTED"},
                 {"status": "VALUED", "approved_total": str(i.approved_total)}, payload.note)
    await db.commit()
    b = (await db.execute(select(Borrower).where(Borrower.id == i.borrower_id))).scalar_one()
    return ok(_insp(i, await _names(db), b, current_user))


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


@router.post("/pawn/inspections/{iid}/reject", dependencies=[Depends(pawn_enabled)])
async def reject_inspection(iid: uuid.UUID, payload: ReasonIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("pawn", "approve")), db: AsyncSession = Depends(get_db)):
    i = await _inspection(db, iid, current_user)
    assert_transition(INSPECTION_TRANSITIONS, i.status, "REJECTED", "Pawn inspection")
    for x in i.items:  # items go back to the customer
        a = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == uuid.UUID(x["asset_id"])))).scalar_one()
        a.status, a.location = "RELEASED", "Returned at inspection"
    i.status, i.valuation_note, i.valued_by, i.valued_at = "REJECTED", payload.reason, current_user.id, _now()
    await _audit(db, request, current_user, "REJECT", "PawnInspection", i.id, None, {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_insp(i, await _names(db), None, current_user))


# ============================================================================ FR-PWN-002/003 ticket, seal, custody, pay-out
class PersonIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    relationship: str = Field(..., min_length=2, max_length=60)
    id_type: str = Field("NATIONAL_ID", max_length=20)
    id_number: str = Field(..., min_length=4, max_length=40)


class TicketIn(BaseModel):
    inspection_id: uuid.UUID
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    term_months: int = Field(..., ge=1, le=36)
    rate: Optional[Decimal] = Field(None, gt=0, max_digits=9, decimal_places=4)
    seal_no: str = Field(..., min_length=2, max_length=40)
    vault_location: str = Field(..., min_length=2, max_length=120)
    second_custodian_id: uuid.UUID
    method: Method = "CASH"
    external_reference: Optional[str] = Field(None, max_length=80)
    authorised_persons: list[PersonIn] = Field(default_factory=list, max_length=3)


@router.post("/pawn/tickets", status_code=201, dependencies=[Depends(pawn_enabled), Depends(payment_limit)])
async def issue_ticket(payload: TicketIn, request: Request, current_user: CurrentUser = Depends(require_permission("pawn", "process")),
                       db: AsyncSession = Depends(get_db)):
    """FR-PWN-002/003: LTV within the product limit, unique seal, vault location with dual control, loan opened and paid out."""
    body = payload.model_dump(mode="json")
    stored = await idem_lookup(db, request, current_user, "pawn.ticket", body)
    if stored is not None:
        return stored
    insp = await _inspection(db, payload.inspection_id, current_user)
    assert_transition(INSPECTION_TRANSITIONS, insp.status, "TICKETED", "Pawn inspection")
    product = await _product(db, insp.product_id)
    today = date.today()
    version = _version(product, today)
    r = rules(version)
    amount, cur = q2(payload.amount), insp.currency
    if cur == "KHR" and amount != amount.to_integral_value():
        raise unprocessable("VALIDATION_FAILED", "KHR amounts have no decimals", "ប្រាក់រៀលមិនមានខ្ទង់ទសភាគ")
    max_amount = q2(insp.approved_total * r["ltv_pct"] / 100)
    if amount > max_amount:
        raise unprocessable("LTV_EXCEEDED", f"The loan may be at most {max_amount} {cur} ({r['ltv_pct']} % of the approved value {insp.approved_total})",
                            "ចំនួនកម្ចីលើសអនុបាតកម្ចីធៀបនឹងតម្លៃ", [{"field": "amount", "code": "LTV_EXCEEDED", "max": str(max_amount)}])
    lim = (version.limits or {}).get(cur) or {}
    if lim and not (Decimal(str(lim.get("min", "0"))) <= amount <= Decimal(str(lim.get("max", amount)))):
        raise unprocessable("AMOUNT_OUT_OF_RANGE", f"Amount must be between {lim.get('min')} and {lim.get('max')} {cur}", "ចំនួនក្រៅដែនកំណត់")
    if not (version.min_term <= payload.term_months <= version.max_term):
        raise unprocessable("TERM_OUT_OF_RANGE", f"Term must be {version.min_term}-{version.max_term} months", "រយៈពេលក្រៅដែនកំណត់")
    rate = payload.rate or version.default_rate
    if not (version.min_rate <= rate <= version.max_rate):
        raise unprocessable("RATE_OUT_OF_RANGE", f"Rate must be {version.min_rate}-{version.max_rate}", "អត្រាការប្រាក់ក្រៅដែនកំណត់")
    seal = payload.seal_no.strip().upper()
    if (await db.execute(select(PawnTicket).where(PawnTicket.seal_no == seal))).scalar_one_or_none():
        raise conflict("SEAL_NOT_UNIQUE", f"Seal number {seal} is already used", "លេខត្រានេះត្រូវបានប្រើរួច")
    second = await _second_custodian(db, current_user, payload.second_custodian_id)
    from app.api.v1.lifecycle import _cash_checks
    b = (await db.execute(select(Borrower).where(Borrower.id == insp.borrower_id))).scalar_one()
    probe = Loan(branch_id=insp.branch_id, currency=cur)
    session = await _cash_checks(db, current_user, probe, payload.method, today, payload.external_reference)
    if session is not None:
        from app.api.v1.repayments import _session_totals
        available = Decimal((await _session_totals(db, session))["expected_now"])
        if amount > available:
            raise conflict("INSUFFICIENT_CASH", f"The session holds {available} {cur}; {amount} is needed", "សាច់ប្រាក់ក្នុងវគ្គមិនគ្រប់គ្រាន់",
                           {"available": str(available)})
    sched = await osvc.schedule_for(db, version, amount=amount, currency=cur, term=payload.term_months, frequency="AT_MATURITY",
                                    amortisation="BULLET", rate=rate, grace_type="NONE", grace_periods=0, disbursement_date=today,
                                    first_due_date=None, branch_id=insp.branch_id)
    number = await next_document_number(db, "PAWN_TICKET", "PWN")
    app = LoanApplication(borrower_id=b.id, branch_id=insp.branch_id, product_id=product.id, product_version_id=version.id, status="PAWN",
                          amount=amount, currency=cur, term=payload.term_months, frequency="AT_MATURITY", amortisation="BULLET",
                          rate=rate, purpose=f"Pawn ticket {number}", expected_disbursement_date=today, approved_amount=amount,
                          approved_term=payload.term_months, approved_rate=rate, decided_at=_now(), created_by=current_user.id)
    app.reference = await next_document_number(db, "APPLICATION", "APP")
    db.add(app)
    await db.flush()
    terms = {"application_reference": app.reference, "product_version_id": str(version.id), "product_version_no": version.version_no,
             "customer_code": b.customer_code, "principal": str(amount), "currency": cur, "term": payload.term_months, "rate": str(rate),
             "rate_unit": version.rate_unit, "interest_method": version.interest_method, "amortisation": "BULLET",
             "frequency": "AT_MATURITY", "day_count": version.day_count, "grace_type": "NONE", "grace_periods": 0, "fees": [],
             "penalty": version.penalty, "business_day_rule": version.business_day_rule, "pawn_ticket": number}
    loan = Loan(account_no=await next_document_number(db, "LOAN", "L", with_year=False), application_id=app.id, borrower_id=b.id,
                branch_id=insp.branch_id, product_version_id=version.id, status="PENDING_DISBURSEMENT", principal=amount, currency=cur,
                term=payload.term_months, rate=rate, rate_unit=version.rate_unit, interest_method=version.interest_method,
                amortisation="BULLET", frequency="AT_MATURITY", day_count=version.day_count, disbursement_date=today,
                first_due_date=date.fromisoformat(sched["installments"][0]["due_date"]), terms_version=1, terms_snapshot=terms,
                schedule=sched, accepted_at=_now(), accepted_by=current_user.id, created_by=current_user.id,
                status_history=[], documents=[])
    db.add(loan)
    await db.flush()
    app.loan_id = loan.id
    d = Disbursement(reference=await next_document_number(db, "DISBURSEMENT", "DSB"), loan_id=loan.id, branch_id=loan.branch_id,
                     status="CONFIRMED", amount=amount, currency=cur, method="CASH" if payload.method == "CASH" else "BANK_TRANSFER",
                     value_date=today, recipient_name=b.name_en, fees=[], fee_total=ZERO, net_amount=amount,
                     external_reference=payload.external_reference, cashier_session_id=session.id if session else None,
                     authorised_by=current_user.id, authorised_at=_now(), executed_by=current_user.id, confirmed_by=current_user.id,
                     confirmed_at=_now(), note=f"Pawn ticket {number}", created_by=current_user.id)
    db.add(d)
    await db.flush()
    from app.api.v1.disbursements import activate
    await activate(db, request, current_user, loan, d)
    maturity = date.fromisoformat(sched["installments"][0]["due_date"])
    persons = [{"name": p.name, "relationship": p.relationship, "id_type": p.id_type,
                "id_last4": crypto.normalise_id(p.id_number)[-4:], "id_hash": _id_hash(p.id_number)} for p in payload.authorised_persons]
    t = PawnTicket(number=number, inspection_id=insp.id, loan_id=loan.id, borrower_id=b.id, branch_id=insp.branch_id, status="ACTIVE",
                   principal=amount, currency=cur, appraised_value=insp.approved_total, ltv_pct=r["ltv_pct"], issue_date=today,
                   maturity_date=maturity, seal_no=seal, vault_location=payload.vault_location, authorised_persons=persons,
                   history=[{"at": _now().isoformat(), "event": "ISSUED", "by": current_user.username, "second": second.username,
                             "maturity": maturity.isoformat()}], created_by=current_user.id)
    db.add(t)
    for x in insp.items:
        a = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == uuid.UUID(x["asset_id"])))).scalar_one()
        db.add(CollateralLink(asset_id=a.id, application_id=app.id, loan_id=loan.id, pledged_value=Decimal(x["approved_value"]),
                              currency=cur, status="PLEDGED", created_by=current_user.id))
        _move(a, "PLEDGED")
        _move(a, "IN_CUSTODY")
        db.add(CollateralMovement(asset_id=a.id, movement="IN", from_location=a.location, to_location=payload.vault_location,
                                  responsible=f"{current_user.username} + {second.username}", moved_at=_now(),
                                  note=f"Sealed {seal}, ticket {number}", created_by=current_user.id))
        a.location = payload.vault_location
    insp.status = "TICKETED"
    await db.flush()
    await _audit(db, request, current_user, "ISSUE", "PawnTicket", t.id, None,
                 {"number": number, "loan": loan.account_no, "amount": str(amount), "seal": seal, "second_custodian": second.username,
                  "maturity": maturity.isoformat(), "disbursement": d.reference})
    resp = ok(await _detail(db, t, current_user))
    await idem_save(db, request, current_user, "pawn.ticket", body, resp)
    await db.commit()
    return resp


@router.get("/pawn/tickets")
async def list_tickets(status: Optional[str] = None, q: Optional[str] = None, overdue: bool = False,
                       current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    stmt = (select(PawnTicket, Loan, Borrower).join(Loan, Loan.id == PawnTicket.loan_id).join(Borrower, Borrower.id == PawnTicket.borrower_id)
            .order_by(PawnTicket.created_at.desc()).limit(500))
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(PawnTicket.branch_id == scope)
    if status:
        stmt = stmt.where(PawnTicket.status.in_(status.split(",")))
    if overdue:
        stmt = stmt.where(PawnTicket.maturity_date < date.today(), PawnTicket.status.in_(OPEN_TICKET))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(PawnTicket.number.ilike(like) | PawnTicket.seal_no.ilike(like) | Borrower.name_en.ilike(like) | Loan.account_no.ilike(like))
    names = await _names(db)
    return ok([_tk(t, names, l, b) for t, l, b in (await db.execute(stmt)).all()])


@router.get("/pawn/tickets/{tid}")
async def get_ticket(tid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    return ok(await _detail(db, await _ticket(db, tid, current_user), current_user))


@router.get("/pawn/tickets/{tid}/ticket.pdf")
async def ticket_pdf(tid: uuid.UUID, lang: Literal["en", "km"] = "en",
                     current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    """FR-PWN-002: the numbered pawn ticket in English or Khmer."""
    from app.services.export_service import render_document_pdf
    t = await _ticket(db, tid, current_user)
    d = await _detail(db, t, current_user)
    s = await get_system_settings(db)
    km = lang == "km"
    L = (lambda en, k: k if km else en)
    loan = (await db.execute(select(Loan).where(Loan.id == t.loan_id))).scalar_one()
    inst = (loan.schedule or {}).get("installments") or [{}]
    meta = [(L("Ticket", "លេខប័ណ្ណ"), t.number), (L("Pledger", "អ្នកបញ្ចាំ"), (d["borrower_name_km"] if km and d["borrower_name_km"] else d["borrower_name"]) or ""),
            (L("Loan account", "គណនីកម្ចី"), loan.account_no), (L("Loan amount", "ចំនួនកម្ចី"), f"{t.principal} {t.currency}"),
            (L("Interest rate", "អត្រាការប្រាក់"), f"{loan.rate} % {L('per year', 'ក្នុងមួយឆ្នាំ') if loan.rate_unit == 'ANNUAL' else L('per month', 'ក្នុងមួយខែ')} ({loan.day_count})"),
            (L("Issued", "ថ្ងៃចេញ"), t.issue_date.strftime("%d/%m/%Y")), (L("Maturity", "ថ្ងៃផុតកំណត់"), t.maturity_date.strftime("%d/%m/%Y")),
            (L("Amount due at maturity", "ចំនួនត្រូវបង់នៅថ្ងៃផុតកំណត់"), f"{inst[-1].get('total', '')} {t.currency}"),
            (L("Seal / vault", "ត្រា / ទីតាំងរក្សា"), f"{t.seal_no} / {t.vault_location}")]
    rows = [[i["code"], i["category"], i["description"], i.get("serial") or "", f"{i.get('weight_g') or ''} {i.get('purity') or ''}".strip(),
             i.get("value") or ""] for i in d["items"]]
    r = rules(await lc.product_version(db, loan))
    note = L(f"Redemption: the items are returned only after full payment, to the pledger or an authorised person showing identification. "
             f"The ticket may be extended up to {r['max_extensions']} times by paying the interest and fees due. Items not redeemed within "
             f"{r['grace_days']} days after maturity are handled under the notice, holding and sale process; any surplus from a sale is paid to the pledger.",
             f"ការលោះ៖ ទ្រព្យនឹងប្រគល់វិញតែបន្ទាប់ពីបង់គ្រប់ចំនួន ដល់អ្នកបញ្ចាំ ឬអ្នកទទួលសិទ្ធិដែលបង្ហាញអត្តសញ្ញាណប័ណ្ណ។ "
             f"ប័ណ្ណអាចពន្យារបានរហូតដល់ {r['max_extensions']} ដង ដោយបង់ការប្រាក់ និងកម្រៃដែលត្រូវបង់។ ទ្រព្យដែលមិនបានលោះក្នុងរយៈពេល "
             f"{r['grace_days']} ថ្ងៃក្រោយថ្ងៃផុតកំណត់ នឹងដំណើរការតាមនីតិវិធីជូនដំណឹង ការរក្សាទុក និងការលក់ ហើយប្រាក់លើសពីការលក់ត្រូវប្រគល់ជូនអ្នកបញ្ចាំ។")
    pdf = render_document_pdf(title=L("PAWN TICKET", "ប័ណ្ណបញ្ចាំ"), subtitle=t.number,
                              org_name=(s.org_name_km if km and getattr(s, "org_name_km", None) else s.org_name_en),
                              org_info=f"{s.address} · {s.phone}", meta_lines=meta,
                              headers=[L("Item", "ទ្រព្យ"), L("Type", "ប្រភេទ"), L("Description", "ការពិពណ៌នា"), L("Serial", "លេខសម្គាល់"),
                                       L("Weight / purity", "ទម្ងន់ / គុណភាព"), L("Value", "តម្លៃ")],
                              rows=rows, totals=[(L("Appraised value", "តម្លៃវាយតម្លៃ"), f"{t.appraised_value} {t.currency}")], footer_note=note)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{t.number}-{lang}.pdf"'})


# ============================================================================ FR-PWN-004 redemption (AT-PWN-01)
class PaymentIn(BaseModel):
    amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    method: Method = "CASH"
    external_reference: Optional[str] = Field(None, max_length=80)


class RedeemIn(BaseModel):
    redeemer_name: str = Field(..., min_length=2, max_length=160)
    redeemer_id_type: str = Field("NATIONAL_ID", max_length=20)
    redeemer_id_number: str = Field(..., min_length=4, max_length=40)
    acknowledged: bool
    second_custodian_id: uuid.UUID
    item_ids: Optional[list[uuid.UUID]] = None  # A1 partial redemption of some items
    payment: Optional[PaymentIn] = None


@router.get("/pawn/tickets/{tid}/redemption-quote")
async def redemption_quote(tid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("pawn", "view")),
                           db: AsyncSession = Depends(get_db)):
    """Amount to redeem today (interest to date per product). Read-only: the session is rolled back."""
    t = await _ticket(db, tid, current_user)
    loan = (await db.execute(select(Loan).where(Loan.id == t.loan_id))).scalar_one()
    if loan.status != "ACTIVE":
        return ok({"total": "0.00", "currency": t.currency, "components": {}, "loan_status": loan.status})
    ctx = await svc.load_ctx(db, loan, current_user.id)
    await svc.accrue(ctx, date.today())
    q = await lc.quote(ctx, date.today(), await lc.product_version(db, loan))
    await db.rollback()
    return ok(q)


@router.post("/pawn/tickets/{tid}/redeem", dependencies=[Depends(pawn_enabled), Depends(payment_limit)])
async def redeem(tid: uuid.UUID, payload: RedeemIn, request: Request, current_user: CurrentUser = Depends(require_permission("pawn", "process")),
                 db: AsyncSession = Depends(get_db)):
    """Items are released only after full payment (or, for a partial redemption, when the items kept still cover the debt
    at the loan-to-value limit) and an identity check of the pledger or an authorised person; acknowledgement recorded."""
    t0 = await _ticket(db, tid, current_user)
    body = {"ticket_id": str(tid), **payload.model_dump(mode="json")}
    async with svc.loan_lock(t0.loan_id):
        stored = await idem_lookup(db, request, current_user, "pawn.redeem", body)
        if stored is not None:
            return stored
        loan = await svc.lock_loan(db, t0.loan_id)
        t = await _ticket(db, tid, current_user)
        if t.status not in ("ACTIVE", "NOTICE_SENT", "DISPOSAL_PENDING"):
            raise conflict("INVALID_STATE", f"Ticket {t.number} is {t.status}", "ប័ណ្ណមិនអាចលោះបាន")
        if not payload.acknowledged:
            raise unprocessable("ACKNOWLEDGEMENT_REQUIRED", "The redeemer must acknowledge receipt of the items", "ត្រូវការការទទួលស្គាល់")
        # identity: pledger or an authorised person (V: redeemer identity matches)
        b = (await db.execute(select(Borrower).where(Borrower.id == t.borrower_id))).scalar_one()
        h = _id_hash(payload.redeemer_id_number)
        who = "PLEDGER" if b.id_number_hash and h == b.id_number_hash else next(
            (f"AUTHORISED: {p['name']}" for p in t.authorised_persons if p.get("id_hash") == h), None)
        if who is None:
            raise AppException(403, "IDENTITY_MISMATCH", "The identification does not match the pledger or an authorised person",
                               "អត្តសញ្ញាណមិនត្រូវនឹងអ្នកបញ្ចាំ ឬអ្នកទទួលសិទ្ធិ")
        second = await _second_custodian(db, current_user, payload.second_custodian_id)
        items = await _items(db, t)
        held = [a for a in items if a.status == "IN_CUSTODY"]
        release = held if not payload.item_ids else [a for a in held if a.id in set(payload.item_ids)]
        if not release:
            raise unprocessable("VALIDATION_FAILED", "No item in custody to release", "គ្មានទ្រព្យក្នុងការរក្សាទុកសម្រាប់ប្រគល់")
        keep = [a for a in held if a not in release]
        today = date.today()
        receipt = None
        ctx = await svc.load_ctx(db, loan, current_user.id)
        if loan.status == "ACTIVE":
            await svc.accrue(ctx, today)
            version = await lc.product_version(db, loan)
            q = await lc.quote(ctx, today, version)
            owing = Decimal(q["total"])
            paying = payload.payment.amount if payload.payment else ZERO
            cover = q2(sum((a.current_value or ZERO for a in keep), ZERO) * t.ltv_pct / 100)
            if not keep and paying < owing:
                raise conflict("OUTSTANDING_BALANCE", f"{q2(owing - paying)} {t.currency} is still owed; items are released only after full payment",
                               "នៅជំពាក់ប្រាក់ ទ្រព្យប្រគល់បានតែបន្ទាប់ពីបង់គ្រប់ចំនួន", {"owing": str(q2(owing - paying)), "total": q["total"]})
            if keep and q2(owing - paying) > cover:
                raise conflict("OUTSTANDING_BALANCE", f"The items kept cover {cover} {t.currency}; pay at least {q2(owing - cover)} to release these items",
                               "ទ្រព្យដែលនៅសល់មិនគ្រប់គ្រាន់សម្រាប់បំណុល", {"owing": str(q2(owing - paying)), "cover": str(cover),
                                                                        "minimum_payment": str(q2(owing - cover))})
            if payload.payment:
                from app.api.v1.lifecycle import _cash_checks
                from app.api.v1.repayments import after_payment
                p = payload.payment
                session = await _cash_checks(db, current_user, loan, p.method, today, p.external_reference)
                full = not keep or paying >= owing
                if full:
                    await lc.prepare_settlement(ctx, today, q)
                    await svc.apply_unapplied(ctx, today)
                    amount = q2(svc.total_due(ctx, today))
                else:
                    amount = q2(paying)
                rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                                amount=amount, currency=loan.currency, method=p.method, value_date=today,
                                kind="SETTLEMENT" if full else "REGULAR", external_reference=p.external_reference, payer_name=payload.redeemer_name,
                                note=f"Pawn redemption {t.number}", status="COMPLETED", cashier_session_id=session.id if session else None,
                                created_by=current_user.id)
                db.add(rep)
                await db.flush()
                await db.refresh(rep, attribute_names=["allocations"])
                if amount > 0:
                    await svc.apply_payment(ctx, rep)
                await after_payment(db, ctx, rep, today)
                rep.balances_after = svc.cache_view(ctx, today)
                receipt = rep.receipt_no
        for a in release:
            if a.status != "RELEASE_AUTHORISED":  # closing the loan may already have authorised the release (FR-CLT-006)
                _move(a, "RELEASE_AUTHORISED")
            _move(a, "RELEASED")
            a.released_at, a.release_authorised_by = _now(), current_user.id
            a.release_receipt = {"redeemer": payload.redeemer_name, "as": who, "acknowledged": True, "ticket": t.number}
            db.add(CollateralMovement(asset_id=a.id, movement="OUT", from_location=a.location, to_location="Returned to redeemer",
                                      responsible=f"{current_user.username} + {second.username}", moved_at=_now(),
                                      note=f"Redeemed by {payload.redeemer_name} ({who})", created_by=current_user.id))
            a.location = "Returned to redeemer"
            lk = (await db.execute(select(CollateralLink).where(CollateralLink.asset_id == a.id, CollateralLink.loan_id == loan.id))).scalars().first()
            if lk:
                lk.status = "RELEASED"
        event = {"at": _now().isoformat(), "event": "REDEEMED" if not keep else "PARTIAL_REDEMPTION", "by": current_user.username,
                 "second": second.username, "redeemer": payload.redeemer_name, "as": who, "items": [a.code for a in release], "receipt": receipt}
        t.history = [*t.history, event]
        if not keep:
            t.status, t.redeemed_at = "REDEEMED", _now()
            t.redemption = {"redeemer": payload.redeemer_name, "id_type": payload.redeemer_id_type,
                            "id_last4": crypto.normalise_id(payload.redeemer_id_number)[-4:], "as": who, "acknowledged": True,
                            "receipt": receipt, "at": _now().isoformat()}
            for dsp in (await db.execute(select(PawnDisposal).where(PawnDisposal.ticket_id == t.id, PawnDisposal.status == "PENDING_APPROVAL"))).scalars().all():
                dsp.status, dsp.decision_note = "REJECTED", "Redeemed before disposal"
        await db.flush()
        await _audit(db, request, current_user, "REDEEM", "PawnTicket", t.id, None, event)
        resp = ok(await _detail(db, t, current_user))
        await idem_save(db, request, current_user, "pawn.redeem", body, resp)
        await db.commit()
        return resp


# ============================================================================ FR-PWN-005 extension (renewal)
async def _extension(ctx: svc.Ctx, t: PawnTicket, months: int, version: LoanProductVersion, on: date) -> dict:
    """Renewal: the current period's interest (in full when renewing before maturity), unpaid charges and the extension fee
    are due now; a new period of `months` on the same principal starts at the current maturity (or today if already past).
    Rows replace the schedule as a new version (history kept)."""
    await lc.bring_to(ctx, on)
    r = rules(version)
    future = [i for i in ctx.insts if not i.billed]
    accrued = q2(sum((i.interest_accrued for i in future), ZERO))
    carried = q2(sum((i.carried_interest for i in future), ZERO))
    billed = [i for i in ctx.insts if i.billed]
    due_int = q2(sum((svc.unpaid(i, "INTEREST") for i in billed), ZERO))
    fee = q2(sum((svc.unpaid(i, "FEE") for i in billed), ZERO))
    pen = q2(sum((svc.unpaid(i, "PENALTY") for i in billed), ZERO))
    principal = q2(sum((i.principal - i.principal_paid for i in ctx.insts), ZERO))
    ext_fee = q2(principal * r["extension_fee_pct"] / 100)
    if ctx.loan.currency == "KHR":
        ext_fee = ext_fee.quantize(Decimal("1"))
    start = max([on] + [i.due_date for i in future])
    unearned = q2(sum((i.interest - i.carried_interest for i in future), ZERO) - accrued)  # rest of the current period
    sched = await osvc.schedule_for(ctx.db, version, amount=principal, currency=ctx.loan.currency, term=months, frequency="AT_MATURITY",
                                    amortisation="BULLET", rate=ctx.loan.rate, grace_type="NONE", grace_periods=0, disbursement_date=start,
                                    first_due_date=None, branch_id=ctx.loan.branch_id)
    nxt = sched["installments"][0]
    interest_now = q2(accrued + unearned + carried + due_int)
    return {"principal": principal, "accrued": accrued, "unearned": unearned, "start": start, "carried": carried, "due_int": due_int, "fee": fee, "pen": pen, "ext_fee": ext_fee,
            "interest_now": interest_now, "total": max(q2(interest_now + fee + pen + ext_fee - ctx.bal.unapplied), ZERO),
            "next": nxt, "period_start": (future[0].period_start if future else on)}


@router.get("/pawn/tickets/{tid}/extension-quote")
async def extension_quote(tid: uuid.UUID, months: int = 1, current_user: CurrentUser = Depends(require_permission("pawn", "view")),
                          db: AsyncSession = Depends(get_db)):
    t = await _ticket(db, tid, current_user)
    loan = (await db.execute(select(Loan).where(Loan.id == t.loan_id))).scalar_one()
    _active(loan)
    version = await lc.product_version(db, loan)
    ctx = await svc.load_ctx(db, loan, current_user.id)
    x = await _extension(ctx, t, months, version, date.today())
    r = rules(version)
    out = {"months": months, "interest_to_date": str(x["interest_now"]), "fees": str(x["fee"]), "penalties": str(x["pen"]),
           "extension_fee": str(x["ext_fee"]), "total": str(x["total"]), "currency": t.currency, "principal": str(x["principal"]),
           "new_maturity": x["next"]["due_date"], "interest_next_period": x["next"]["interest"],
           "extensions_used": t.extensions, "max_extensions": r["max_extensions"]}
    await db.rollback()  # quote only
    return ok(out)


class ExtendIn(BaseModel):
    months: int = Field(1, ge=1, le=12)
    method: Method = "CASH"
    external_reference: Optional[str] = Field(None, max_length=80)
    expected_total: Decimal = Field(..., ge=0, max_digits=18, decimal_places=2)


@router.post("/pawn/tickets/{tid}/extend", dependencies=[Depends(pawn_enabled), Depends(payment_limit)])
async def extend(tid: uuid.UUID, payload: ExtendIn, request: Request, current_user: CurrentUser = Depends(require_permission("pawn", "process")),
                 db: AsyncSession = Depends(get_db)):
    t0 = await _ticket(db, tid, current_user)
    body = {"ticket_id": str(tid), **payload.model_dump(mode="json")}
    async with svc.loan_lock(t0.loan_id):
        stored = await idem_lookup(db, request, current_user, "pawn.extend", body)
        if stored is not None:
            return stored
        loan = await svc.lock_loan(db, t0.loan_id)
        t = await _ticket(db, tid, current_user)
        _active(loan)
        if t.status not in ("ACTIVE", "NOTICE_SENT"):
            raise conflict("INVALID_STATE", f"Ticket {t.number} is {t.status}", "ប័ណ្ណមិនអាចពន្យារបាន")
        version = await lc.product_version(db, loan)
        r = rules(version)
        if t.extensions >= r["max_extensions"]:
            raise conflict("EXTENSION_LIMIT", f"The product allows {r['max_extensions']} extensions", "ចំនួនដងពន្យារលើសកំណត់")
        if not (version.min_term <= payload.months <= version.max_term):
            raise unprocessable("TERM_OUT_OF_RANGE", f"Extension must be {version.min_term}-{version.max_term} months", "រយៈពេលក្រៅដែនកំណត់")
        today = date.today()
        from app.api.v1.lifecycle import _cash_checks
        session = await _cash_checks(db, current_user, loan, payload.method, today, payload.external_reference)
        ctx = await svc.load_ctx(db, loan, current_user.id)
        x = await _extension(ctx, t, payload.months, version, today)
        if q2(payload.expected_total) != x["total"]:
            raise conflict("QUOTE_OUTDATED", f"The extension amount is {x['total']}", "ចំនួនពន្យារបានផ្លាស់ប្តូរ", {"total": str(x["total"])})
        # accrued interest of the closing period becomes due now (already recognised as income by accrual)
        if x["accrued"]:
            ctx.txn("INTEREST_DUE", "INTEREST_ACCRUED", -x["accrued"], today, "PAWN_EXTENSION", t.id, note=f"{t.number}: period closed on extension")
            ctx.txn("INTEREST_DUE", "INTEREST_DUE", x["accrued"], today, "PAWN_EXTENSION", t.id, note=f"{t.number}: period closed on extension")
        if x["unearned"]:  # the rest of the current period's interest is charged now (renewal before maturity)
            j = await ctx.journal(today, "PAWN_EXTENSION", t.id, f"{t.number}: interest of the current period charged on renewal",
                                  [dr("INTEREST_RECEIVABLE", x["unearned"]), cr("INTEREST_INCOME", x["unearned"])])
            ctx.txn("INTEREST_DUE", "INTEREST_DUE", x["unearned"], today, "PAWN_EXTENSION", t.id, journal_id=j.id if j else None,
                    note=f"{t.number}: current period interest on renewal")
        nxt = x["next"]
        rows = [{"period_start": x["period_start"], "due_date": today, "principal": ZERO, "interest": x["interest_now"],
                 "carried_interest": x["interest_now"], "fee": x["fee"], "penalty": x["pen"], "billed": True},
                {"period_start": x["start"], "due_date": date.fromisoformat(nxt["due_date"]),
                 "payment_due_date": date.fromisoformat(nxt["payment_due_date"]), "principal": x["principal"],
                 "interest": Decimal(nxt["interest"]), "billed": False}]
        old_maturity = t.maturity_date
        v = await lc.new_version(ctx, rows, today)
        if x["ext_fee"] > 0:
            await svc.charge(ctx, 1, "FEE", x["ext_fee"], today, f"Pawn extension fee {t.number}", "PAWN_EXTENSION_FEE")
        await svc.apply_unapplied(ctx, today)
        amount = q2(svc.total_due(ctx, today))
        rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id, amount=amount,
                        currency=loan.currency, method=payload.method, value_date=today, kind="EXTENSION",
                        external_reference=payload.external_reference, note=f"Pawn extension {t.number}", status="COMPLETED",
                        cashier_session_id=session.id if session else None, created_by=current_user.id)
        db.add(rep)
        await db.flush()
        await db.refresh(rep, attribute_names=["allocations"])
        if amount > 0:
            await svc.apply_payment(ctx, rep)
        from app.api.v1.repayments import after_payment
        await after_payment(db, ctx, rep, today)
        t.maturity_date, t.extensions = date.fromisoformat(nxt["due_date"]), t.extensions + 1
        if t.status == "NOTICE_SENT":
            t.status, t.notice_sent_on, t.holding_until = "ACTIVE", None, None
        loan.terms_snapshot = {**(loan.terms_snapshot or {}), "pawn_maturity": nxt["due_date"], "pawn_extensions": t.extensions}
        event = {"at": _now().isoformat(), "event": "EXTENDED", "by": current_user.username, "months": payload.months,
                 "from": old_maturity.isoformat(), "to": nxt["due_date"], "paid": str(amount), "receipt": rep.receipt_no, "schedule_version": v}
        t.history = [*t.history, event]
        await _audit(db, request, current_user, "EXTEND", "PawnTicket", t.id, {"maturity": old_maturity.isoformat()}, event)
        resp = ok(await _detail(db, t, current_user))
        await idem_save(db, request, current_user, "pawn.extend", body, resp)
        await db.commit()
        return resp


# ============================================================================ FR-PWN-006 / BR-PWN-001 unredeemed items
class NoticeIn(BaseModel):
    channel: Literal["LETTER", "SMS", "PHONE", "VISIT"]
    note: Optional[str] = Field(None, max_length=1000)


@router.post("/pawn/tickets/{tid}/notice", dependencies=[Depends(pawn_enabled)])
async def record_notice(tid: uuid.UUID, payload: NoticeIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("pawn", "approve")), db: AsyncSession = Depends(get_db)):
    """Step 1: after maturity + grace the pledger is notified; the holding period starts after the notice period."""
    t = await _ticket(db, tid, current_user)
    loan = (await db.execute(select(Loan).where(Loan.id == t.loan_id))).scalar_one()
    r = rules(await lc.product_version(db, loan))
    today = date.today()
    if today <= t.maturity_date + timedelta(days=r["grace_days"]):
        raise conflict("GRACE_NOT_OVER", f"The grace period ends on {(t.maturity_date + timedelta(days=r['grace_days'])).isoformat()}",
                       "រយៈពេលអនុគ្រោះមិនទាន់ផុត")
    assert_transition(TICKET_TRANSITIONS, t.status, "NOTICE_SENT", "Pawn ticket")
    t.status, t.notice_sent_on, t.notice_channel = "NOTICE_SENT", today, payload.channel
    t.holding_until = today + timedelta(days=r["notice_days"] + r["holding_days"])
    t.history = [*t.history, {"at": _now().isoformat(), "event": "NOTICE", "by": current_user.username, "channel": payload.channel,
                              "holding_until": t.holding_until.isoformat()}]
    await _audit(db, request, current_user, "NOTICE", "PawnTicket", t.id, None,
                 {"channel": payload.channel, "holding_until": t.holding_until.isoformat()}, payload.note)
    await db.commit()
    return ok(await _detail(db, t, current_user))


class DisposeIn(BaseModel):
    reason: str = Field(..., min_length=5, max_length=1000)
    minimum_price: Optional[Decimal] = Field(None, gt=0, max_digits=18, decimal_places=2)


@router.post("/pawn/tickets/{tid}/dispose", status_code=201, dependencies=[Depends(pawn_enabled)])
async def request_disposal(tid: uuid.UUID, payload: DisposeIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("pawn", "update")), db: AsyncSession = Depends(get_db)):
    """Step 2 (BR-PWN-001): only after notice and the holding period, and only once the legal process is confirmed (V-04)."""
    t = await _ticket(db, tid, current_user)
    if not await legal_verified(db):
        raise conflict("LEGAL_PROCESS_NOT_VERIFIED", "Disposal is blocked until the legal process for pawned items is confirmed (V-04)",
                       "ការលក់ទ្រព្យត្រូវបានបិទរហូតដល់នីតិវិធីច្បាប់ត្រូវបានបញ្ជាក់")
    if t.status != "NOTICE_SENT" or not t.holding_until:
        raise conflict("PROCESS_STEP_MISSING", "Record the notice to the pledger first", "សូមកត់ត្រាការជូនដំណឹងជាមុន")
    if date.today() < t.holding_until:
        raise conflict("HOLDING_PERIOD", f"Items are held until {t.holding_until.isoformat()}", "ទ្រព្យកំពុងស្ថិតក្នុងរយៈពេលរក្សាទុក")
    loan = (await db.execute(select(Loan).where(Loan.id == t.loan_id))).scalar_one()
    ctx = await svc.load_ctx(db, loan, current_user.id)
    owing = q2(sum((getattr(ctx.bal, f) for f in lc.OWED), ZERO) - ctx.bal.unapplied)
    assert_transition(TICKET_TRANSITIONS, t.status, "DISPOSAL_PENDING", "Pawn ticket")
    d = PawnDisposal(number=await next_document_number(db, "PAWN_DISPOSAL", "PDS"), ticket_id=t.id, branch_id=t.branch_id,
                     status="PENDING_APPROVAL", reason=payload.reason, outstanding_at_request=owing, minimum_price=payload.minimum_price,
                     created_by=current_user.id)
    db.add(d)
    t.status = "DISPOSAL_PENDING"
    await db.flush()
    await _audit(db, request, current_user, "REQUEST_DISPOSAL", "PawnDisposal", d.id, None,
                 {"number": d.number, "ticket": t.number, "owing": str(owing)}, payload.reason)
    from app.api.v1.notifications import notify
    await notify(db, title=f"Pawn disposal {d.number} waiting for approval", severity="WARNING", href="/pawn", role_code="BRMGR",
                 entity_type="PawnDisposal", entity_id=str(d.id))
    await db.commit()
    return ok(_dsp(d, await _names(db), current_user))


async def _disposal(db, did, user) -> PawnDisposal:
    d = (await db.execute(select(PawnDisposal).where(PawnDisposal.id == did))).scalar_one_or_none()
    if not d:
        raise not_found("Disposal")
    ensure_in_scope(user, d.branch_id, "Disposal")
    return d


class NoteIn(BaseModel):
    comment: Optional[str] = Field(None, max_length=1000)


@router.post("/pawn/disposals/{did}/approve", dependencies=[Depends(pawn_enabled)])
async def approve_disposal(did: uuid.UUID, payload: NoteIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("pawn", "approve")), db: AsyncSession = Depends(get_db)):
    d = await _disposal(db, did, current_user)
    assert_transition(DISPOSAL_TRANSITIONS, d.status, "APPROVED", "Disposal")
    assert_not_self_approval(d.created_by, current_user.id)
    t = (await db.execute(select(PawnTicket).where(PawnTicket.id == d.ticket_id))).scalar_one()
    assert_transition(TICKET_TRANSITIONS, t.status, "DISPOSAL_APPROVED", "Pawn ticket")
    d.status, d.decided_by, d.decided_at, d.decision_note = "APPROVED", current_user.id, _now(), payload.comment
    t.status = "DISPOSAL_APPROVED"
    await _audit(db, request, current_user, "APPROVE_DISPOSAL", "PawnDisposal", d.id, {"status": "PENDING_APPROVAL"}, {"status": "APPROVED"},
                 payload.comment)
    await db.commit()
    return ok(_dsp(d, await _names(db), current_user))


@router.post("/pawn/disposals/{did}/reject", dependencies=[Depends(pawn_enabled)])
async def reject_disposal(did: uuid.UUID, payload: ReasonIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("pawn", "approve")), db: AsyncSession = Depends(get_db)):
    d = await _disposal(db, did, current_user)
    assert_transition(DISPOSAL_TRANSITIONS, d.status, "REJECTED", "Disposal")
    assert_not_self_approval(d.created_by, current_user.id)
    t = (await db.execute(select(PawnTicket).where(PawnTicket.id == d.ticket_id))).scalar_one()
    d.status, d.decided_by, d.decided_at, d.decision_note = "REJECTED", current_user.id, _now(), payload.reason
    if t.status == "DISPOSAL_PENDING":
        t.status = "NOTICE_SENT"
    await _audit(db, request, current_user, "REJECT_DISPOSAL", "PawnDisposal", d.id, None, {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_dsp(d, await _names(db), current_user))


class SaleIn(BaseModel):
    sale_amount: Decimal = Field(..., gt=0, max_digits=18, decimal_places=2)
    buyer: str = Field(..., min_length=2, max_length=160)
    method: Method = "CASH"
    external_reference: Optional[str] = Field(None, max_length=80)
    second_custodian_id: uuid.UUID


@router.post("/pawn/disposals/{did}/sale", dependencies=[Depends(pawn_enabled), Depends(payment_limit)])
async def record_sale(did: uuid.UUID, payload: SaleIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("pawn", "process")), db: AsyncSession = Depends(get_db)):
    """Step 3: sale proceeds applied to the loan (waterfall); a surplus is held for the pledger, a deficit stays owed."""
    d0 = await _disposal(db, did, current_user)
    t0 = (await db.execute(select(PawnTicket).where(PawnTicket.id == d0.ticket_id))).scalar_one()
    body = {"disposal_id": str(did), **payload.model_dump(mode="json")}
    async with svc.loan_lock(t0.loan_id):
        stored = await idem_lookup(db, request, current_user, "pawn.sale", body)
        if stored is not None:
            return stored
        loan = await svc.lock_loan(db, t0.loan_id)
        d = await _disposal(db, did, current_user)
        assert_transition(DISPOSAL_TRANSITIONS, d.status, "SOLD", "Disposal")
        t = (await db.execute(select(PawnTicket).where(PawnTicket.id == d.ticket_id))).scalar_one()
        if d.minimum_price is not None and payload.sale_amount < d.minimum_price:
            raise conflict("BELOW_MINIMUM_PRICE", f"The approved minimum price is {d.minimum_price}", "តម្លៃលក់ទាបជាងតម្លៃអប្បបរមា")
        second = await _second_custodian(db, current_user, payload.second_custodian_id)
        today = date.today()
        from app.api.v1.lifecycle import _cash_checks
        from app.api.v1.repayments import after_payment
        session = await _cash_checks(db, current_user, loan, payload.method, today, payload.external_reference)
        ctx = await svc.load_ctx(db, loan, current_user.id)
        amount = q2(payload.sale_amount)
        held = [a for a in await _items(db, t) if a.status == "IN_CUSTODY"]  # before closing the loan authorises a release
        rep = None
        if loan.status == "ACTIVE":
            # everything becomes due on the sale date (settlement installment), then the proceeds are applied
            await svc.accrue(ctx, today)
            q = await lc.quote(ctx, today, await lc.product_version(db, loan))
            await lc.prepare_settlement(ctx, today, q)
            await svc.apply_unapplied(ctx, today)
            rep = Repayment(receipt_no=await next_document_number(db, "RECEIPT", "RCP"), loan_id=loan.id, branch_id=loan.branch_id,
                            amount=amount, currency=loan.currency, method=payload.method, value_date=today, kind="DISPOSAL",
                            external_reference=payload.external_reference, payer_name=payload.buyer,
                            note=f"Sale of pawned items, {d.number}", status="COMPLETED", cashier_session_id=session.id if session else None,
                            created_by=current_user.id)
            db.add(rep)
            await db.flush()
            await db.refresh(rep, attribute_names=["allocations"])
            await svc.apply_payment(ctx, rep)
            await after_payment(db, ctx, rep, today)
            rep.balances_after = svc.cache_view(ctx, today)
        owing = q2(sum((getattr(ctx.bal, f) for f in lc.OWED), ZERO))
        d.status, d.sale_amount, d.sale_date, d.buyer = "SOLD", amount, today, payload.buyer
        d.repayment_id = rep.id if rep else None
        d.surplus, d.deficit = q2(ctx.bal.unapplied), owing
        for a in held:
            _move(a, "DISPOSED")
            db.add(CollateralMovement(asset_id=a.id, movement="OUT", from_location=a.location, to_location=f"Sold to {payload.buyer}",
                                      responsible=f"{current_user.username} + {second.username}", moved_at=_now(),
                                      note=f"Disposal {d.number}", created_by=current_user.id))
            a.location = f"Sold ({d.number})"
        assert_transition(TICKET_TRANSITIONS, t.status, "DISPOSED", "Pawn ticket")
        t.status = "DISPOSED"
        t.history = [*t.history, {"at": _now().isoformat(), "event": "DISPOSED", "by": current_user.username, "sale": str(amount),
                                  "surplus": str(d.surplus), "deficit": str(d.deficit), "receipt": rep.receipt_no if rep else None}]
        await db.flush()
        await _audit(db, request, current_user, "SELL", "PawnDisposal", d.id, {"status": "APPROVED"},
                     {"status": "SOLD", "sale": str(amount), "surplus": str(d.surplus), "deficit": str(d.deficit),
                      "receipt": rep.receipt_no if rep else None})
        if d.surplus and d.surplus > 0:
            from app.api.v1.notifications import notify
            await notify(db, title=f"Pawn sale {d.number}: surplus {d.surplus} {t.currency} payable to the pledger", severity="WARNING",
                         href=f"/loans/{loan.id}", role_code="BRMGR", entity_type="PawnDisposal", entity_id=str(d.id))
        resp = ok(_dsp(d, await _names(db), current_user))
        await idem_save(db, request, current_user, "pawn.sale", body, resp)
        await db.commit()
        return resp


@router.get("/pawn/disposals")
async def list_disposals(status: Optional[str] = None, current_user: CurrentUser = Depends(require_permission("pawn", "view")),
                         db: AsyncSession = Depends(get_db)):
    stmt = select(PawnDisposal, PawnTicket).join(PawnTicket, PawnTicket.id == PawnDisposal.ticket_id).order_by(PawnDisposal.created_at.desc()).limit(300)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(PawnDisposal.branch_id == scope)
    if status:
        stmt = stmt.where(PawnDisposal.status.in_(status.split(",")))
    names = await _names(db)
    return ok([{**_dsp(d, names, current_user), "ticket_number": t.number, "currency": t.currency} for d, t in (await db.execute(stmt)).all()])


# ============================================================================ FR-PWN-003 custody movements and incidents
class MoveIn(BaseModel):
    to_location: str = Field(..., min_length=2, max_length=120)
    second_custodian_id: uuid.UUID
    note: Optional[str] = Field(None, max_length=500)


@router.post("/pawn/tickets/{tid}/move", dependencies=[Depends(pawn_enabled)])
async def move_items(tid: uuid.UUID, payload: MoveIn, request: Request,
                     current_user: CurrentUser = Depends(require_permission("pawn", "update")), db: AsyncSession = Depends(get_db)):
    """Every vault movement is recorded with two people (dual control)."""
    t = await _ticket(db, tid, current_user)
    second = await _second_custodian(db, current_user, payload.second_custodian_id)
    moved = []
    for a in await _items(db, t):
        if a.status != "IN_CUSTODY":
            continue
        db.add(CollateralMovement(asset_id=a.id, movement="TRANSFER", from_location=a.location, to_location=payload.to_location,
                                  responsible=f"{current_user.username} + {second.username}", moved_at=_now(), note=payload.note,
                                  created_by=current_user.id))
        a.location = payload.to_location
        moved.append(a.code)
    old = t.vault_location
    t.vault_location = payload.to_location
    t.history = [*t.history, {"at": _now().isoformat(), "event": "MOVED", "by": current_user.username, "second": second.username,
                              "from": old, "to": payload.to_location}]
    await _audit(db, request, current_user, "MOVE", "PawnTicket", t.id, {"location": old}, {"location": payload.to_location, "items": moved})
    await db.commit()
    return ok(await _detail(db, t, current_user))


@router.get("/pawn/tickets/{tid}/movements")
async def ticket_movements(tid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("pawn", "view")),
                           db: AsyncSession = Depends(get_db)):
    t = await _ticket(db, tid, current_user)
    items = {a.id: a.code for a in await _items(db, t)}
    rows = (await db.execute(select(CollateralMovement).where(CollateralMovement.asset_id.in_(list(items))).order_by(CollateralMovement.moved_at))).scalars().all()
    return ok([{"item": items[m.asset_id], "movement": m.movement, "from": m.from_location, "to": m.to_location, "responsible": m.responsible,
                "at": m.moved_at.isoformat(), "note": m.note} for m in rows])


class IncidentIn(BaseModel):
    asset_id: uuid.UUID
    kind: Literal["MISSING", "DAMAGED"]
    description: str = Field(..., min_length=5, max_length=2000)


@router.post("/pawn/incidents", status_code=201, dependencies=[Depends(pawn_enabled)])
async def report_incident(payload: IncidentIn, request: Request, current_user: CurrentUser = Depends(require_permission("pawn", "update")),
                          db: AsyncSession = Depends(get_db)):
    a = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == payload.asset_id))).scalar_one_or_none()
    if not a:
        raise not_found("Item")
    ensure_in_scope(current_user, a.branch_id, "Item")
    lk = (await db.execute(select(CollateralLink).where(CollateralLink.asset_id == a.id))).scalars().first()
    t = (await db.execute(select(PawnTicket).where(PawnTicket.loan_id == lk.loan_id))).scalar_one_or_none() if lk and lk.loan_id else None
    i = PawnIncident(asset_id=a.id, ticket_id=t.id if t else None, branch_id=a.branch_id, kind=payload.kind, description=payload.description,
                     status="OPEN", created_by=current_user.id)
    db.add(i)
    await db.flush()
    await _audit(db, request, current_user, "INCIDENT", "PawnIncident", i.id, None, {"item": a.code, "kind": payload.kind,
                                                                                    "ticket": t.number if t else None}, payload.description)
    from app.api.v1.notifications import notify
    for role in ("BRMGR", "OWNER"):  # escalation
        await notify(db, title=f"Pawn item {a.code} reported {payload.kind.lower()}", message=payload.description[:300], severity="ERROR",
                     href="/pawn?tab=incidents", role_code=role, entity_type="PawnIncident", entity_id=str(i.id))
    await db.commit()
    return ok({"id": str(i.id), "item": a.code, "kind": i.kind, "status": i.status, "ticket": t.number if t else None})


class ResolveIn(BaseModel):
    resolution: str = Field(..., min_length=5, max_length=2000)


@router.post("/pawn/incidents/{iid}/resolve", dependencies=[Depends(pawn_enabled)])
async def resolve_incident(iid: uuid.UUID, payload: ResolveIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("pawn", "approve")), db: AsyncSession = Depends(get_db)):
    i = (await db.execute(select(PawnIncident).where(PawnIncident.id == iid))).scalar_one_or_none()
    if not i:
        raise not_found("Incident")
    ensure_in_scope(current_user, i.branch_id, "Incident")
    if i.status != "OPEN":
        raise conflict("INVALID_STATE", "The incident is already resolved", "ករណីនេះបានដោះស្រាយរួច")
    i.status, i.resolution, i.resolved_by = "RESOLVED", payload.resolution, current_user.id
    await _audit(db, request, current_user, "RESOLVE", "PawnIncident", i.id, {"status": "OPEN"}, {"status": "RESOLVED"}, payload.resolution)
    await db.commit()
    return ok({"id": str(i.id), "status": i.status})


@router.get("/pawn/incidents")
async def list_incidents(current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(PawnIncident, CollateralAsset).join(CollateralAsset, CollateralAsset.id == PawnIncident.asset_id).order_by(PawnIncident.created_at.desc()).limit(300)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(PawnIncident.branch_id == scope)
    names = await _names(db)
    return ok([{"id": str(i.id), "item": a.code, "description_item": a.description, "kind": i.kind, "description": i.description,
                "status": i.status, "resolution": i.resolution, "reported_by": names.get(i.created_by), "resolved_by": names.get(i.resolved_by),
                "at": i.created_at.isoformat()} for i, a in (await db.execute(stmt)).all()])


# ============================================================================ FR-PWN-007 vault reconciliation
class VaultCountIn(BaseModel):
    branch_id: Optional[uuid.UUID] = None
    seals_counted: list[str] = Field(default_factory=list, max_length=5000)
    second_counter_id: uuid.UUID
    note: Optional[str] = Field(None, max_length=1000)


@router.post("/pawn/vault-counts", status_code=201, dependencies=[Depends(pawn_enabled)])
async def vault_count(payload: VaultCountIn, request: Request, current_user: CurrentUser = Depends(require_permission("pawn", "approve")),
                      db: AsyncSession = Depends(get_db)):
    """Seal numbers found in the vault vs. tickets whose items are in custody: missing and unexpected seals are listed."""
    branch = branch_scope(current_user) or payload.branch_id or current_user.branch_id
    if branch is None:
        raise unprocessable("VALIDATION_FAILED", "Choose the branch", "សូមជ្រើសសាខា")
    second = await _second_custodian(db, current_user, payload.second_counter_id)
    tickets = (await db.execute(select(PawnTicket).where(PawnTicket.branch_id == branch, PawnTicket.status.in_(OPEN_TICKET)))).scalars().all()
    expected = sorted({t.seal_no for t in tickets})
    counted = sorted({s.strip().upper() for s in payload.seals_counted if s.strip()})
    missing, unexpected = sorted(set(expected) - set(counted)), sorted(set(counted) - set(expected))
    c = PawnVaultCount(branch_id=branch, count_date=date.today(), second_counter_id=second.id, counted=counted, expected=expected,
                       missing=missing, unexpected=unexpected, status="MATCHED" if not missing and not unexpected else "DIFFERENCES",
                       note=payload.note, created_by=current_user.id)
    db.add(c)
    await db.flush()
    await _audit(db, request, current_user, "VAULT_COUNT", "PawnVaultCount", c.id, None,
                 {"expected": len(expected), "counted": len(counted), "missing": missing, "unexpected": unexpected, "second": second.username})
    if c.status != "MATCHED":
        from app.api.v1.notifications import notify
        await notify(db, title="Pawn vault count: differences found", message=f"Missing: {', '.join(missing) or '-'}; unexpected: {', '.join(unexpected) or '-'}",
                     severity="ERROR", href="/pawn?tab=vault", role_code="OWNER")
    await db.commit()
    return ok(_vc(c, await _names(db)))


def _vc(c: PawnVaultCount, names: dict) -> dict:
    return {"id": str(c.id), "count_date": c.count_date.isoformat(), "status": c.status, "expected": c.expected, "counted": c.counted,
            "missing": c.missing, "unexpected": c.unexpected, "counted_by": names.get(c.created_by), "second": names.get(c.second_counter_id),
            "note": c.note}


@router.get("/pawn/vault-counts")
async def list_vault_counts(current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(PawnVaultCount).order_by(PawnVaultCount.created_at.desc()).limit(100)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(PawnVaultCount.branch_id == scope)
    names = await _names(db)
    return ok([_vc(c, names) for c in (await db.execute(stmt)).scalars().all()])


@router.get("/pawn/staff")
async def custodians(current_user: CurrentUser = Depends(require_permission("pawn", "view")), db: AsyncSession = Depends(get_db)):
    """Second-person choices for dual control: active staff of the branch other than the caller."""
    stmt = select(User).where(User.is_active.is_(True), User.id != current_user.id)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where((User.branch_id == scope) | (User.branch_id.is_(None)))
    return ok([{"id": str(u.id), "username": u.username, "name": u.full_name_en} for u in (await db.execute(stmt.order_by(User.username))).scalars().all()])
