"""CLT (§6.10): collateral register, valuations, links with coverage, custody movements, release control, guarantors."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import crypto
from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import AuditLog, Branch, User
from app.models.borrowers import Borrower
from app.models.collateral import (
    COLLATERAL_TRANSITIONS, COLLATERAL_TYPES, CollateralAsset, CollateralLink, CollateralMovement, CollateralValuation,
    GuaranteeLink, Guarantor,
)
from app.models.origination import CLOSED_LOAN_STATUSES, OPEN_APPLICATION_STATUSES, Loan, LoanApplication
from app.schemas.common import ok
from app.services.common import assert_transition, get_system_settings, next_document_number, paginate, record_audit_log

router = APIRouter(tags=["Collateral & Guarantors"])
LINKABLE_APP = ("DRAFT", "SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS", "PENDING_CREDIT_ASSESSMENT")
ACTIVE_LINK = ("PROPOSED", "PLEDGED")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=7)).date()


def sod(m: str, km: str) -> AppException:
    return AppException(403, "SOD_VIOLATION", m, km)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


# ----------------------------------------------------------------------------- schemas
class AssetIn(BaseModel):
    collateral_type: Literal["LAND_TITLE", "VEHICLE", "MOTORCYCLE", "JEWELLERY", "EQUIPMENT", "DEPOSIT", "OTHER"]
    identifier: str = Field(..., min_length=2, max_length=80)
    description: str = Field(..., min_length=3, max_length=1000)
    owner_name: str = Field(..., min_length=2, max_length=160)
    owner_borrower_id: Optional[uuid.UUID] = None
    branch_id: Optional[uuid.UUID] = None
    location: Optional[str] = Field(None, max_length=200)


class AssetPatch(BaseModel):
    description: Optional[str] = Field(None, min_length=3, max_length=1000)
    owner_name: Optional[str] = Field(None, min_length=2, max_length=160)
    location: Optional[str] = Field(None, max_length=200)


class VerifyIn(BaseModel):
    result: Literal["VERIFIED", "FAILED"]
    evidence: str = Field(..., min_length=3, max_length=2000)


class ValuationIn(BaseModel):
    value: Decimal = Field(..., gt=0)
    currency: Literal["USD", "KHR"] = "USD"
    valuation_date: date
    method: Literal["MARKET_COMPARISON", "PURCHASE_PRICE", "APPRAISER_REPORT", "WEIGHT_PURITY"]
    valuer: str = Field(..., min_length=2, max_length=160)
    note: Optional[str] = Field(None, max_length=1000)


class MovementIn(BaseModel):
    movement: Literal["IN", "TRANSFER", "OUT"]
    to_location: Optional[str] = Field(None, max_length=200)
    responsible: str = Field(..., min_length=2, max_length=160)
    moved_at: Optional[datetime] = None
    note: Optional[str] = Field(None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class ReleaseRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)
    exception: bool = False  # request release while obligations are outstanding (needs authorisation)


class ReleaseIn(BaseModel):
    received_by: str = Field(..., min_length=2, max_length=160)
    note: Optional[str] = Field(None, max_length=1000)


class LinkIn(BaseModel):
    asset_id: uuid.UUID
    pledged_value: Decimal = Field(..., gt=0)
    currency: Optional[Literal["USD", "KHR"]] = None


class SubstituteIn(BaseModel):
    new_asset_id: uuid.UUID
    pledged_value: Optional[Decimal] = Field(None, gt=0)
    reason: str = Field(..., min_length=3, max_length=1000)


class GuarantorIn(BaseModel):
    name_en: str = Field(..., min_length=2, max_length=160)
    name_km: Optional[str] = Field(None, max_length=160)
    phone: str = Field(..., pattern=r"^0[1-9][0-9]{7,8}$")
    address: Optional[str] = Field(None, max_length=500)
    occupation: Optional[str] = Field(None, max_length=120)
    monthly_income: Optional[Decimal] = Field(None, ge=0)
    id_type: Optional[str] = None
    id_number: Optional[str] = Field(None, max_length=40)
    borrower_id: Optional[uuid.UUID] = None
    branch_id: Optional[uuid.UUID] = None


class GuaranteeIn(BaseModel):
    guarantor_id: Optional[uuid.UUID] = None
    guarantor: Optional[GuarantorIn] = None
    relationship: str = Field(..., min_length=2, max_length=60)
    scope: Literal["FULL", "LIMITED"] = "FULL"
    amount: Optional[Decimal] = Field(None, gt=0)


# ----------------------------------------------------------------------------- serializers
async def _revaluation_months(db) -> int:
    s = await get_system_settings(db)
    return int(((s.extra or {}).get("collateral") or {}).get("revaluation_months", 12))


def _needs_revaluation(a: CollateralAsset, months: int) -> bool:
    """BR-CLT-002: valuation older than the configured age (delinquency trigger arrives with phase 5)."""
    if a.status in ("RELEASED", "SUBSTITUTED"):
        return False
    return a.valued_on is None or a.valued_on < _today() - timedelta(days=round(months * 30.44))


def _asset(a: CollateralAsset, names: dict, months: int, branches: dict) -> dict:
    br = branches.get(a.branch_id)
    return {"id": str(a.id), "code": a.code, "collateral_type": a.collateral_type, "identifier": a.identifier,
            "description": a.description, "owner_name": a.owner_name,
            "owner_borrower_id": str(a.owner_borrower_id) if a.owner_borrower_id else None,
            "branch_id": str(a.branch_id), "branch_code": br.code if br else None, "location": a.location, "status": a.status,
            "verification_result": a.verification_result, "verification_evidence": a.verification_evidence,
            "verified_by": names.get(a.verified_by), "verified_at": a.verified_at.isoformat() if a.verified_at else None,
            "current_value": str(a.current_value) if a.current_value is not None else None, "currency": a.currency,
            "valued_on": a.valued_on.isoformat() if a.valued_on else None, "needs_revaluation": _needs_revaluation(a, months),
            "cross_collateral_approved": a.cross_collateral_approved_by is not None,
            "cross_collateral_reason": a.cross_collateral_reason,
            "release_requested_by": names.get(a.release_requested_by), "release_reason": a.release_reason,
            "release_exception": a.release_exception, "release_authorised_by": names.get(a.release_authorised_by),
            "released_at": a.released_at.isoformat() if a.released_at else None, "release_receipt": a.release_receipt,
            "created_by": names.get(a.created_by), "created_at": a.created_at.isoformat()}


async def _load(db, asset_id: uuid.UUID, user: CurrentUser) -> CollateralAsset:
    a = (await db.execute(select(CollateralAsset).where(CollateralAsset.id == asset_id).options(
        selectinload(CollateralAsset.valuations), selectinload(CollateralAsset.links), selectinload(CollateralAsset.movements)))).scalar_one_or_none()
    if not a:
        raise not_found("Collateral")
    ensure_in_scope(user, a.branch_id, "Collateral")
    return a


async def _open_obligations(db, a: CollateralAsset, exclude_app: Optional[uuid.UUID] = None) -> list[dict]:
    """Links that still bind the asset: open applications and loans not closed (BR-CLT-001/003)."""
    out = []
    for l in a.links:
        if l.status not in ACTIVE_LINK or l.application_id == exclude_app:
            continue
        if l.loan_id:
            loan = (await db.execute(select(Loan).where(Loan.id == l.loan_id))).scalar_one_or_none()
            if loan and loan.status not in CLOSED_LOAN_STATUSES:
                out.append({"loan_id": str(loan.id), "account_no": loan.account_no, "status": loan.status})
        else:
            app = (await db.execute(select(LoanApplication).where(LoanApplication.id == l.application_id))).scalar_one_or_none()
            if app and app.status in OPEN_APPLICATION_STATUSES:
                out.append({"application_id": str(app.id), "reference": app.reference, "status": app.status})
    return out


async def _detail(db, a: CollateralAsset, user: CurrentUser) -> dict:
    names = await _names(db)
    branches = {b.id: b for b in (await db.execute(select(Branch))).scalars().all()}
    out = _asset(a, names, await _revaluation_months(db), branches)
    apps = {x.id: x for x in (await db.execute(select(LoanApplication).where(
        LoanApplication.id.in_([l.application_id for l in a.links])))).scalars().all()} if a.links else {}
    loans = {x.id: x for x in (await db.execute(select(Loan).where(
        Loan.id.in_([l.loan_id for l in a.links if l.loan_id])))).scalars().all()} if any(l.loan_id for l in a.links) else {}
    hist = (await db.execute(select(AuditLog).where(AuditLog.entity_type == "Collateral", AuditLog.entity_id == str(a.id))
                             .order_by(AuditLog.seq))).scalars().all()
    out.update({
        "valuations": [{"id": str(v.id), "value": str(v.value), "currency": v.currency, "valuation_date": v.valuation_date.isoformat(),
                        "method": v.method, "valuer": v.valuer, "note": v.note, "recorded_by": names.get(v.created_by)}
                       for v in a.valuations],
        "links": [{"id": str(l.id), "application_id": str(l.application_id),
                   "application_reference": apps[l.application_id].reference if l.application_id in apps else None,
                   "loan_id": str(l.loan_id) if l.loan_id else None,
                   "account_no": loans[l.loan_id].account_no if l.loan_id in loans else None,
                   "loan_status": loans[l.loan_id].status if l.loan_id in loans else None,
                   "pledged_value": str(l.pledged_value), "currency": l.currency, "status": l.status,
                   "cross_collateral": l.cross_collateral, "created_at": l.created_at.isoformat()} for l in a.links],
        "movements": [{"id": str(m.id), "movement": m.movement, "from_location": m.from_location, "to_location": m.to_location,
                       "responsible": m.responsible, "moved_at": m.moved_at.isoformat(), "note": m.note,
                       "recorded_by": names.get(m.created_by)} for m in a.movements],
        "open_obligations": await _open_obligations(db, a),
        "history": [{"action": h.action, "by": names.get(h.user_id), "at": h.created_at.isoformat(), "reason": h.reason,
                     "new_values": h.new_values} for h in hist],
    })
    return out


# ----------------------------------------------------------------------------- register
@router.get("/collateral")
async def list_collateral(q: Optional[str] = None, status: Optional[str] = None, collateral_type: Optional[str] = None,
                          needs_revaluation: bool = False, page: int = 1, page_size: int = 25,
                          current_user: CurrentUser = Depends(require_permission("collateral", "view")),
                          db: AsyncSession = Depends(get_db)):
    stmt = select(CollateralAsset)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(CollateralAsset.branch_id == scope)
    if status:
        stmt = stmt.where(CollateralAsset.status.in_(status.split(",")))
    if collateral_type:
        stmt = stmt.where(CollateralAsset.collateral_type == collateral_type)
    months = await _revaluation_months(db)
    if needs_revaluation:
        cutoff = _today() - timedelta(days=round(months * 30.44))
        stmt = stmt.where(CollateralAsset.status.notin_(("RELEASED", "SUBSTITUTED")),
                          or_(CollateralAsset.valued_on.is_(None), CollateralAsset.valued_on < cutoff))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(CollateralAsset.code.ilike(like), CollateralAsset.identifier.ilike(like),
                              CollateralAsset.description.ilike(like), CollateralAsset.owner_name.ilike(like)))
    rows, total, page, page_size = await paginate(db, stmt.order_by(CollateralAsset.created_at.desc()), page, page_size)
    names = await _names(db)
    branches = {b.id: b for b in (await db.execute(select(Branch))).scalars().all()}
    return ok([_asset(a, names, months, branches) for a in rows], page=page, page_size=page_size, total=total)


@router.post("/collateral", status_code=201)
async def register(payload: AssetIn, request: Request,
                   current_user: CurrentUser = Depends(require_permission("collateral", "create")),
                   db: AsyncSession = Depends(get_db)):
    ident = payload.identifier.strip().upper()
    dup = (await db.execute(select(CollateralAsset).where(CollateralAsset.collateral_type == payload.collateral_type,
                                                          CollateralAsset.identifier == ident))).scalar_one_or_none()
    if dup:  # BR-CLT-001
        raise conflict("COLLATERAL_IDENTIFIER_EXISTS", f"{payload.collateral_type} {ident} is already registered as {dup.code}",
                       f"ទ្រព្យធានានេះបានចុះបញ្ជីរួចហើយ ({dup.code})", {"existing_id": str(dup.id), "code": dup.code})
    branch_id = payload.branch_id or current_user.branch_id
    if payload.owner_borrower_id:
        b = (await db.execute(select(Borrower).where(Borrower.id == payload.owner_borrower_id))).scalar_one_or_none()
        if not b:
            raise not_found("Borrower")
        ensure_in_scope(current_user, b.branch_id, "Borrower")
        branch_id = payload.branch_id or b.branch_id
    if branch_id is None:
        raise unprocessable("ERR_VALIDATION_FAILED", "Choose a branch", "សូមជ្រើសរើសសាខា")
    ensure_in_scope(current_user, branch_id, "Branch")
    a = CollateralAsset(code=await next_document_number(db, "COLLATERAL", "CL", with_year=False),
                        collateral_type=payload.collateral_type, identifier=ident, description=payload.description,
                        owner_name=payload.owner_name, owner_borrower_id=payload.owner_borrower_id, branch_id=branch_id,
                        location=payload.location, status="REGISTERED", created_by=current_user.id,
                        valuations=[], links=[], movements=[], release_receipt={})
    db.add(a)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "Collateral", a.id, None,
                 {"code": a.code, "type": a.collateral_type, "identifier": a.identifier})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.get("/collateral/{asset_id}")
async def get_asset(asset_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("collateral", "view")),
                    db: AsyncSession = Depends(get_db)):
    return ok(await _detail(db, await _load(db, asset_id, current_user), current_user))


@router.patch("/collateral/{asset_id}")
async def update_asset(asset_id: uuid.UUID, payload: AssetPatch, request: Request,
                       current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                       db: AsyncSession = Depends(get_db)):
    a = await _load(db, asset_id, current_user)
    data = payload.model_dump(exclude_unset=True)
    old = {k: getattr(a, k) for k in data}
    for k, v in data.items():
        setattr(a, k, v)
    await _audit(db, request, current_user, "UPDATE", "Collateral", a.id, old, data)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/verify")
async def verify(asset_id: uuid.UUID, payload: VerifyIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                 db: AsyncSession = Depends(get_db)):
    """FR-CLT-002: ownership verification evidence and verifier."""
    a = await _load(db, asset_id, current_user)
    if a.status not in ("REGISTERED", "UNDER_VERIFICATION", "ACCEPTED", "PLEDGED", "IN_CUSTODY"):
        raise conflict("INVALID_STATUS_TRANSITION", f"Collateral is {a.status}", "ស្ថានភាពទ្រព្យធានាមិនអនុញ្ញាត")
    a.verification_result, a.verification_evidence = payload.result, payload.evidence
    a.verified_by, a.verified_at = current_user.id, _now()
    if a.status in ("REGISTERED", "UNDER_VERIFICATION"):
        a.status = "ACCEPTED" if payload.result == "VERIFIED" else "UNDER_VERIFICATION"
    await _audit(db, request, current_user, "VERIFY", "Collateral", a.id, None, {"result": payload.result, "status": a.status})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/valuations", status_code=201)
async def add_valuation(asset_id: uuid.UUID, payload: ValuationIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                        db: AsyncSession = Depends(get_db)):
    """FR-CLT-003 / BR-CLT-002: valuation with method, valuer and date (never in the future)."""
    a = await _load(db, asset_id, current_user)
    if payload.valuation_date > _today():
        raise unprocessable("VALUATION_DATE_IN_FUTURE", "Valuation date cannot be in the future", "ថ្ងៃវាយតម្លៃមិនអាចនៅអនាគត",
                            [{"field": "valuation_date", "code": "VALUATION_DATE_IN_FUTURE"}])
    if a.status in ("RELEASED", "SUBSTITUTED"):
        raise conflict("INVALID_STATUS_TRANSITION", f"Collateral is {a.status}", "ទ្រព្យធានាត្រូវបានដោះលែង")
    payload.value = payload.value.quantize(Decimal("0.01"))
    a.valuations.append(CollateralValuation(value=payload.value, currency=payload.currency, valuation_date=payload.valuation_date,
                                            method=payload.method, valuer=payload.valuer, note=payload.note, created_by=current_user.id))
    if a.valued_on is None or payload.valuation_date >= a.valued_on:
        old = {"value": a.current_value, "currency": a.currency, "valued_on": a.valued_on}
        a.current_value, a.currency, a.valued_on = payload.value, payload.currency, payload.valuation_date
    else:
        old = None
    await db.flush()
    await _audit(db, request, current_user, "VALUATION", "Collateral", a.id, old,
                 {"value": payload.value, "currency": payload.currency, "date": payload.valuation_date, "method": payload.method,
                  "valuer": payload.valuer})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/movements", status_code=201)
async def add_movement(asset_id: uuid.UUID, payload: MovementIn, request: Request,
                       current_user: CurrentUser = Depends(require_permission("collateral", "process")),
                       db: AsyncSession = Depends(get_db)):
    """FR-CLT-005: custody in / transfer / out with responsible person and date."""
    a = await _load(db, asset_id, current_user)
    if payload.movement in ("IN", "TRANSFER") and not payload.to_location:
        raise unprocessable("ERR_VALIDATION_FAILED", "Give the custody location", "សូមបញ្ចូលទីតាំងរក្សាទុក")
    if payload.movement == "OUT" and a.status not in ("RELEASED", "RELEASE_AUTHORISED", "ACCEPTED", "REGISTERED", "UNDER_VERIFICATION"):
        raise conflict("OBLIGATIONS_OUTSTANDING", "Pledged collateral leaves custody only through an authorised release",
                       "ទ្រព្យធានាដែលបានដាក់បញ្ចាំ ចេញបានតែតាមការដោះលែងដែលបានអនុញ្ញាត")
    moved_at = payload.moved_at or _now()
    a.movements.append(CollateralMovement(movement=payload.movement, from_location=a.location, to_location=payload.to_location,
                                          responsible=payload.responsible, moved_at=moved_at, note=payload.note,
                                          created_by=current_user.id))
    prev_loc = a.location
    if payload.movement in ("IN", "TRANSFER"):
        a.location = payload.to_location
        if payload.movement == "IN" and a.status == "PLEDGED":
            a.status = "IN_CUSTODY"
    await db.flush()
    await _audit(db, request, current_user, f"CUSTODY_{payload.movement}", "Collateral", a.id, {"location": prev_loc},
                 {"location": a.location, "responsible": payload.responsible})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/cross-collateral")
async def approve_cross_collateral(asset_id: uuid.UUID, payload: ReasonIn, request: Request,
                                   current_user: CurrentUser = Depends(require_permission("collateral", "approve")),
                                   db: AsyncSession = Depends(get_db)):
    """FR-CLT-007: allow this asset to secure more than one open loan."""
    a = await _load(db, asset_id, current_user)
    a.cross_collateral_approved_by, a.cross_collateral_reason = current_user.id, payload.reason
    await _audit(db, request, current_user, "APPROVE_CROSS_COLLATERAL", "Collateral", a.id, None, {"approved": True}, payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


# ----------------------------------------------------------------------------- release (FR-CLT-006, BR-CLT-003)
@router.post("/collateral/{asset_id}/release-request")
async def release_request(asset_id: uuid.UUID, payload: ReleaseRequest, request: Request,
                          current_user: CurrentUser = Depends(require_permission("collateral", "process")),
                          db: AsyncSession = Depends(get_db)):
    a = await _load(db, asset_id, current_user)
    if a.status in ("RELEASED", "SUBSTITUTED", "RELEASE_AUTHORISED"):
        raise conflict("INVALID_STATUS_TRANSITION", f"Collateral is {a.status}", "ស្ថានភាពទ្រព្យធានាមិនអនុញ្ញាត")
    open_ = await _open_obligations(db, a)
    if open_ and not payload.exception:  # AT-CLT-01
        raise conflict("OBLIGATIONS_OUTSTANDING", "The secured obligations are not settled; release needs an authorised exception",
                       "កាតព្វកិច្ចមិនទាន់ទូទាត់; ការដោះលែងត្រូវការការលើកលែងដែលបានអនុញ្ញាត", {"open": open_})
    a.release_requested_by, a.release_reason, a.release_exception = current_user.id, payload.reason, bool(open_)
    if not open_:
        if a.status in ("PLEDGED", "IN_CUSTODY"):  # settled pledges; unpledged assets may be returned directly
            assert_transition(COLLATERAL_TRANSITIONS, a.status, "RELEASE_AUTHORISED", "Collateral")
        prev = a.status
        a.status, a.release_authorised_by = "RELEASE_AUTHORISED", current_user.id
        await _audit(db, request, current_user, "AUTHORISE_RELEASE", "Collateral", a.id, {"status": prev}, {"status": a.status}, payload.reason)
    else:
        await _audit(db, request, current_user, "REQUEST_RELEASE_EXCEPTION", "Collateral", a.id, None, {"open": open_}, payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/release-authorise")
async def release_authorise(asset_id: uuid.UUID, payload: ReasonIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("collateral", "approve")),
                            db: AsyncSession = Depends(get_db)):
    """Exceptional release while obligations are outstanding: a different user with authority (BR-SEC-003)."""
    a = await _load(db, asset_id, current_user)
    if not a.release_exception or not a.release_requested_by or a.status in ("RELEASE_AUTHORISED", "RELEASED"):
        raise conflict("INVALID_STATUS_TRANSITION", "There is no exceptional release request to authorise", "គ្មានសំណើដោះលែងពិសេស")
    if a.release_requested_by == current_user.id:
        raise sod("The requester cannot authorise the exceptional release", "អ្នកស្នើមិនអាចអនុញ្ញាតការដោះលែងបានទេ")
    prev = a.status
    a.status, a.release_authorised_by = "RELEASE_AUTHORISED", current_user.id
    await _audit(db, request, current_user, "AUTHORISE_RELEASE_EXCEPTION", "Collateral", a.id, {"status": prev},
                 {"status": a.status}, payload.reason)
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/release")
async def release(asset_id: uuid.UUID, payload: ReleaseIn, request: Request,
                  current_user: CurrentUser = Depends(require_permission("collateral", "process")),
                  db: AsyncSession = Depends(get_db)):
    a = await _load(db, asset_id, current_user)
    assert_transition(COLLATERAL_TRANSITIONS, a.status, "RELEASED", "Collateral")
    if a.status == "ACCEPTED" and await _open_obligations(db, a):
        raise conflict("OBLIGATIONS_OUTSTANDING", "The secured obligations are not settled", "កាតព្វកិច្ចមិនទាន់ទូទាត់")
    prev = a.status
    a.status, a.released_at = "RELEASED", _now()
    a.release_receipt = {"received_by": payload.received_by, "note": payload.note, "released_by": current_user.username,
                         "released_at": a.released_at.isoformat(), "exception": a.release_exception}
    for l in a.links:
        if l.status in ACTIVE_LINK:
            l.status = "RELEASED"
    a.movements.append(CollateralMovement(movement="OUT", from_location=a.location, to_location=None,
                                          responsible=payload.received_by, moved_at=a.released_at, note="Released to owner",
                                          created_by=current_user.id))
    await db.flush()
    await _audit(db, request, current_user, "RELEASE", "Collateral", a.id, {"status": prev}, {"status": "RELEASED",
                 "received_by": payload.received_by})
    await db.commit()
    return ok(await _detail(db, a, current_user))


@router.post("/collateral/{asset_id}/substitute")
async def substitute(asset_id: uuid.UUID, payload: SubstituteIn, request: Request,
                     current_user: CurrentUser = Depends(require_permission("collateral", "approve")),
                     db: AsyncSession = Depends(get_db)):
    """FR-CLT-007: replace pledged collateral with another asset, with approval."""
    old = await _load(db, asset_id, current_user)
    new = await _load(db, payload.new_asset_id, current_user)
    links = [l for l in old.links if l.status in ACTIVE_LINK]
    if not links:
        raise conflict("INVALID_STATUS_TRANSITION", "This asset secures nothing to substitute", "ទ្រព្យនេះមិនបានធានាអ្វីទេ")
    if new.status in ("RELEASED", "SUBSTITUTED") or (await _open_obligations(db, new) and new.cross_collateral_approved_by is None):
        raise conflict("COLLATERAL_ALREADY_PLEDGED", "The replacement asset is not available", "ទ្រព្យជំនួសមិនអាចប្រើបាន")
    for l in links:
        l.status = "SUBSTITUTED"
        new.links.append(CollateralLink(application_id=l.application_id, loan_id=l.loan_id,
                                        pledged_value=payload.pledged_value or l.pledged_value, currency=l.currency,
                                        status="PLEDGED" if l.loan_id else "PROPOSED", created_by=current_user.id))
    prev = old.status
    old.status = "SUBSTITUTED"
    if any(l.loan_id for l in links) and new.status in ("REGISTERED", "UNDER_VERIFICATION", "ACCEPTED"):
        new.status = "PLEDGED"
    await db.flush()
    await _audit(db, request, current_user, "SUBSTITUTE", "Collateral", old.id, {"status": prev},
                 {"status": "SUBSTITUTED", "replacement": new.code}, payload.reason)
    await db.commit()
    return ok(await _detail(db, new, current_user))


# ----------------------------------------------------------------------------- application links (FR-APP-003, FR-CLT-004)
async def _app(db, app_id: uuid.UUID, user: CurrentUser) -> LoanApplication:
    a = (await db.execute(select(LoanApplication).where(LoanApplication.id == app_id))).scalar_one_or_none()
    if not a:
        raise not_found("Application")
    ensure_in_scope(user, a.branch_id, "Application")
    if a.status not in LINKABLE_APP:
        raise conflict("APPLICATION_NOT_EDITABLE", "Security can change only before the credit decision",
                       "អាចប្តូរការធានាបានតែមុនការសម្រេចឥណទាន")
    return a


@router.post("/loan-applications/{app_id}/collateral", status_code=201)
async def link_collateral(app_id: uuid.UUID, payload: LinkIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                          db: AsyncSession = Depends(get_db)):
    app = await _app(db, app_id, current_user)
    a = await _load(db, payload.asset_id, current_user)
    if a.status in ("RELEASED", "SUBSTITUTED", "RELEASE_AUTHORISED"):
        raise conflict("COLLATERAL_NOT_AVAILABLE", f"Collateral is {a.status}", "ទ្រព្យធានាមិនអាចប្រើបាន")
    if any(l.application_id == app.id and l.status in ACTIVE_LINK for l in a.links):
        raise conflict("ALREADY_LINKED", "This collateral is already linked to the application", "ទ្រព្យនេះបានភ្ជាប់រួចហើយ")
    open_ = await _open_obligations(db, a, exclude_app=app.id)
    if open_ and a.cross_collateral_approved_by is None:  # AT-CLT-02
        raise conflict("COLLATERAL_ALREADY_PLEDGED", f"{a.code} already secures another open loan or application; "
                       "cross-collateralisation must be approved first", "ទ្រព្យនេះកំពុងធានាកម្ចីផ្សេង", {"open": open_})
    a.links.append(CollateralLink(application_id=app.id, pledged_value=payload.pledged_value.quantize(Decimal("0.01")),
                                  currency=payload.currency or app.currency, status="PROPOSED", cross_collateral=bool(open_),
                                  created_by=current_user.id))
    await db.flush()
    await _audit(db, request, current_user, "LINK_COLLATERAL", "LoanApplication", app.id, None,
                 {"asset": a.code, "pledged_value": payload.pledged_value})
    await db.commit()
    return ok({"linked": True, "asset_id": str(a.id)})


@router.delete("/loan-applications/{app_id}/collateral/{link_id}")
async def unlink_collateral(app_id: uuid.UUID, link_id: uuid.UUID, request: Request,
                            current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                            db: AsyncSession = Depends(get_db)):
    app = await _app(db, app_id, current_user)
    l = (await db.execute(select(CollateralLink).where(CollateralLink.id == link_id, CollateralLink.application_id == app.id))).scalar_one_or_none()
    if not l:
        raise not_found("Link")
    l.status = "RELEASED"
    await _audit(db, request, current_user, "UNLINK_COLLATERAL", "LoanApplication", app.id, None, {"link": str(l.id)})
    await db.commit()
    return ok({"removed": True})


# ----------------------------------------------------------------------------- guarantors (FR-CLT-009/010)
def _guarantor(g: Guarantor) -> dict:
    return {"id": str(g.id), "name_en": g.name_en, "name_km": g.name_km, "phone": g.phone, "address": g.address,
            "occupation": g.occupation, "monthly_income": str(g.monthly_income) if g.monthly_income is not None else None,
            "id_type": g.id_type, "id_masked": crypto.mask(g.id_last4), "borrower_id": str(g.borrower_id) if g.borrower_id else None}


async def _new_guarantor(db, payload: GuarantorIn, branch_id: uuid.UUID, user: CurrentUser) -> Guarantor:
    norm = crypto.normalise_id(payload.id_number) if payload.id_number else None
    g = Guarantor(branch_id=payload.branch_id or branch_id, borrower_id=payload.borrower_id, name_en=payload.name_en,
                  name_km=payload.name_km, phone=payload.phone, address=payload.address, occupation=payload.occupation,
                  monthly_income=payload.monthly_income, id_type=payload.id_type,
                  id_number_enc=crypto.encrypt(norm) if norm else None, id_last4=norm[-4:] if norm else None,
                  created_by=user.id, links=[])
    db.add(g)
    await db.flush()
    return g


@router.get("/guarantors")
async def list_guarantors(q: Optional[str] = None, current_user: CurrentUser = Depends(require_permission("collateral", "view")),
                          db: AsyncSession = Depends(get_db)):
    stmt = select(Guarantor)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Guarantor.branch_id == scope)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Guarantor.name_en.ilike(like), Guarantor.name_km.ilike(like), Guarantor.phone.ilike(like)))
    return ok([_guarantor(g) for g in (await db.execute(stmt.order_by(Guarantor.name_en).limit(100))).scalars().all()])


@router.post("/guarantors", status_code=201)
async def create_guarantor(payload: GuarantorIn, request: Request,
                           current_user: CurrentUser = Depends(require_permission("collateral", "create")),
                           db: AsyncSession = Depends(get_db)):
    branch = payload.branch_id or current_user.branch_id
    if branch is None:
        raise unprocessable("ERR_VALIDATION_FAILED", "Choose a branch", "សូមជ្រើសរើសសាខា")
    ensure_in_scope(current_user, branch, "Branch")
    g = await _new_guarantor(db, payload, branch, current_user)
    await _audit(db, request, current_user, "CREATE", "Guarantor", g.id, None, {"name_en": g.name_en, "id_masked": crypto.mask(g.id_last4)})
    await db.commit()
    return ok(_guarantor(g))


@router.post("/loan-applications/{app_id}/guarantors", status_code=201)
async def link_guarantor(app_id: uuid.UUID, payload: GuaranteeIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                         db: AsyncSession = Depends(get_db)):
    app = await _app(db, app_id, current_user)
    if payload.guarantor_id:
        g = (await db.execute(select(Guarantor).where(Guarantor.id == payload.guarantor_id))).scalar_one_or_none()
        if not g:
            raise not_found("Guarantor")
        ensure_in_scope(current_user, g.branch_id, "Guarantor")
    elif payload.guarantor:
        g = await _new_guarantor(db, payload.guarantor, app.branch_id, current_user)
    else:
        raise unprocessable("ERR_VALIDATION_FAILED", "Choose or register a guarantor", "សូមជ្រើសរើស ឬចុះឈ្មោះអ្នកធានា")
    if g.borrower_id and g.borrower_id == app.borrower_id:
        raise unprocessable("ERR_VALIDATION_FAILED", "The borrower cannot guarantee their own loan", "អ្នកខ្ចីមិនអាចធានាខ្លួនឯង")
    if payload.scope == "LIMITED" and not payload.amount:
        raise unprocessable("ERR_VALIDATION_FAILED", "A limited guarantee needs an amount", "ការធានាមានកំណត់ត្រូវការចំនួន")
    link = GuaranteeLink(guarantor_id=g.id, application_id=app.id, relationship_=payload.relationship, scope=payload.scope,
                         amount=payload.amount if payload.scope == "LIMITED" else None, currency=app.currency,
                         status="PROPOSED", created_by=current_user.id)
    db.add(link)
    await db.flush()
    await _audit(db, request, current_user, "LINK_GUARANTOR", "LoanApplication", app.id, None,
                 {"guarantor": g.name_en, "scope": payload.scope, "amount": payload.amount})
    await db.commit()
    return ok({"linked": True, "link_id": str(link.id), "guarantor": _guarantor(g)})


@router.delete("/loan-applications/{app_id}/guarantors/{link_id}")
async def unlink_guarantor(app_id: uuid.UUID, link_id: uuid.UUID, request: Request,
                           current_user: CurrentUser = Depends(require_permission("collateral", "update")),
                           db: AsyncSession = Depends(get_db)):
    app = await _app(db, app_id, current_user)
    l = (await db.execute(select(GuaranteeLink).where(GuaranteeLink.id == link_id, GuaranteeLink.application_id == app.id))).scalar_one_or_none()
    if not l:
        raise not_found("Link")
    l.status, l.release_reason = "RELEASED", "Removed before decision"
    await _audit(db, request, current_user, "UNLINK_GUARANTOR", "LoanApplication", app.id, None, {"link": str(l.id)})
    await db.commit()
    return ok({"removed": True})


@router.post("/guarantee-links/{link_id}/release")
async def release_guarantee(link_id: uuid.UUID, payload: ReasonIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("collateral", "approve")),
                            db: AsyncSession = Depends(get_db)):
    """FR-CLT-010: release on settlement, or by approved amendment (reason recorded)."""
    l = (await db.execute(select(GuaranteeLink).where(GuaranteeLink.id == link_id))).scalar_one_or_none()
    if not l:
        raise not_found("Guarantee")
    app = (await db.execute(select(LoanApplication).where(LoanApplication.id == l.application_id))).scalar_one()
    ensure_in_scope(current_user, app.branch_id, "Guarantee")
    if l.status not in ("PROPOSED", "APPROVED", "ACTIVE"):
        raise conflict("INVALID_STATUS_TRANSITION", f"Guarantee is {l.status}", "ការធានាមិនសកម្ម")
    loan = (await db.execute(select(Loan).where(Loan.id == l.loan_id))).scalar_one_or_none() if l.loan_id else None
    basis = "SETTLEMENT" if loan and loan.status in CLOSED_LOAN_STATUSES else "AMENDMENT"
    prev = l.status
    l.status, l.released_by, l.release_reason = "RELEASED", current_user.id, f"{basis}: {payload.reason}"
    await _audit(db, request, current_user, "RELEASE_GUARANTEE", "LoanApplication", app.id, {"status": prev},
                 {"status": "RELEASED", "basis": basis}, payload.reason)
    await db.commit()
    return ok({"released": True, "basis": basis})
