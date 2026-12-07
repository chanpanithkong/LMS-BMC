"""PRD + CALC: loan products, versions with maker-checker, schedule preview (§6.5, §6.9, §10)."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import Branch, User
from app.models.products import PRODUCT_TYPES, VERSION_TRANSITIONS, LoanProduct, LoanProductVersion
from app.schemas.common import ok
from app.services.calendar import load_calendar
from app.services.common import assert_transition, record_audit_log
from app.services.engine import VALID_COMBINATIONS, EngineError, Schedule, Terms, generate_schedule

router = APIRouter(tags=["Loan Products & Calculations"])

FREQUENCIES = ("WEEKLY", "BIWEEKLY", "MONTHLY", "QUARTERLY", "AT_MATURITY")
AMORTISATIONS = ("EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET")
DAY_COUNTS = ("30/360", "ACT/365", "ACT/366", "ACT/ACT")
GRACE_TYPES = ("NONE", "PRINCIPAL", "FULL_CAPITALISED")


# ----------------------------------------------------------------------------- schemas
class Limit(BaseModel):
    min: Decimal = Field(..., gt=0)
    max: Decimal = Field(..., gt=0)


class Fee(BaseModel):
    code: Literal["APPLICATION", "PROCESSING", "DISBURSEMENT", "COLLATERAL", "EARLY_REPAYMENT"]
    basis: Literal["PERCENT", "FIXED"]
    value: Decimal = Field(..., ge=0)
    currency: Optional[Literal["USD", "KHR"]] = None
    timing: Literal["UPFRONT", "DEDUCTED", "ON_EVENT"] = "DEDUCTED"


class VersionBody(BaseModel):
    effective_from: date
    change_summary: Optional[str] = None
    limits: Dict[Literal["USD", "KHR"], Limit]
    min_term: int = Field(..., ge=1, le=600)
    max_term: int = Field(..., ge=1, le=600)
    interest_method: Literal["REDUCING", "FLAT", "SIMPLE"]
    rate_type: Literal["FIXED", "VARIABLE"] = "FIXED"
    rate_unit: Literal["ANNUAL", "MONTHLY"] = "ANNUAL"
    default_rate: Decimal = Field(..., ge=0)
    min_rate: Decimal = Field(..., ge=0)
    max_rate: Decimal = Field(..., ge=0)
    rate_index: Optional[str] = None
    rate_margin: Optional[Decimal] = None
    day_count: Literal["30/360", "ACT/365", "ACT/366", "ACT/ACT"]
    frequencies: List[Literal["WEEKLY", "BIWEEKLY", "MONTHLY", "QUARTERLY", "AT_MATURITY"]]
    amortisations: List[Literal["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET"]]
    grace_types: List[Literal["NONE", "PRINCIPAL", "FULL_CAPITALISED"]] = Field(default_factory=lambda: ["NONE"])
    max_grace_periods: int = Field(0, ge=0, le=24)
    business_day_rule: Literal["FOLLOWING", "PRECEDING", "MODIFIED_FOLLOWING", "NONE"] = "FOLLOWING"
    khr_rounding_increment: Optional[Decimal] = Field(None, ge=1)
    fees: List[Fee] = Field(default_factory=list)
    penalty: Dict[str, Any] = Field(default_factory=dict)
    collateral: Dict[str, Any] = Field(default_factory=dict)
    guarantor: Dict[str, Any] = Field(default_factory=dict)
    eligibility: Dict[str, Any] = Field(default_factory=dict)
    approval_matrix: List[Dict[str, Any]] = Field(default_factory=list)
    required_documents: List[str] = Field(default_factory=list)
    early_repayment: Dict[str, Any] = Field(default_factory=dict)
    rescheduling: Dict[str, Any] = Field(default_factory=dict)
    delinquency: Dict[str, Any] = Field(default_factory=dict)
    disbursement: Dict[str, Any] = Field(default_factory=dict)  # phase 9: {"tranches_allowed", "max_tranches"}


class ProductCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=20, pattern=r"^[A-Z0-9-]+$")
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = None
    description: Optional[str] = None
    product_type: str
    version: VersionBody


class ProductPatch(BaseModel):
    name_en: Optional[str] = Field(None, min_length=2, max_length=120)
    name_km: Optional[str] = None
    description: Optional[str] = None


class VersionPatch(VersionBody):
    row_version: int


class Decision(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)


class RetireBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class PreviewBody(BaseModel):
    principal: Decimal = Field(..., gt=0)
    currency: Literal["USD", "KHR"] = "USD"
    term: int = Field(..., ge=1, le=600)
    annual_rate: Optional[Decimal] = Field(None, ge=0)
    rate_unit: Literal["ANNUAL", "MONTHLY"] = "ANNUAL"
    interest_method: Optional[Literal["REDUCING", "FLAT", "SIMPLE"]] = None
    amortisation: Optional[Literal["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET"]] = None
    day_count: Optional[Literal["30/360", "ACT/365", "ACT/366", "ACT/ACT"]] = None
    frequency: Optional[Literal["WEEKLY", "BIWEEKLY", "MONTHLY", "QUARTERLY", "AT_MATURITY"]] = None
    disbursement_date: date
    first_due_date: Optional[date] = None
    grace_type: Literal["NONE", "PRINCIPAL", "FULL_CAPITALISED"] = "NONE"
    grace_periods: int = Field(0, ge=0, le=24)
    rounding_increment: Optional[Decimal] = Field(None, ge=1)
    product_version_id: Optional[uuid.UUID] = None
    calendar_code: Optional[str] = None


# ----------------------------------------------------------------------------- helpers
def _err(code: str, message: str, message_km: str, field: Optional[str] = None) -> dict:
    return {"code": code, "field": field, "message": message, "message_km": message_km}


def validate_version(v: VersionBody | LoanProductVersion) -> list[dict]:
    """§6.5 validation rules: min ≤ max, valid method combinations (§10.2), rate inside its range."""
    errs: list[dict] = []
    for ccy, lim in (v.limits or {}).items():
        lo, hi = (Decimal(str(lim["min"])), Decimal(str(lim["max"]))) if isinstance(lim, dict) else (lim.min, lim.max)
        if lo > hi:
            errs.append(_err("ERR_VALIDATION_FAILED", f"{ccy} minimum principal exceeds maximum", f"ប្រាក់ដើមអប្បបរមា {ccy} លើសអតិបរមា", "limits"))
    if not v.limits:
        errs.append(_err("ERR_VALIDATION_FAILED", "At least one currency is required", "តម្រូវឱ្យមានរូបិយប័ណ្ណយ៉ាងហោចណាស់មួយ", "limits"))
    if v.min_term > v.max_term:
        errs.append(_err("ERR_VALIDATION_FAILED", "Minimum term exceeds maximum term", "រយៈពេលអប្បបរមាលើសអតិបរមា", "min_term"))
    if not (Decimal(v.min_rate) <= Decimal(v.default_rate) <= Decimal(v.max_rate)):
        errs.append(_err("ERR_VALIDATION_FAILED", "Default rate must lie within the permitted range", "អត្រាលំនាំដើមត្រូវស្ថិតក្នុងចន្លោះ", "default_rate"))
    if not v.frequencies:
        errs.append(_err("ERR_VALIDATION_FAILED", "Choose at least one repayment frequency", "ជ្រើសរើសប្រេកង់យ៉ាងហោចណាស់មួយ", "frequencies"))
    if not v.amortisations:
        errs.append(_err("ERR_VALIDATION_FAILED", "Choose at least one amortisation method", "ជ្រើសរើសវិធីរំលស់យ៉ាងហោចណាស់មួយ", "amortisations"))
    bad = [a for a in v.amortisations if a not in VALID_COMBINATIONS[v.interest_method]]
    if bad:
        errs.append(_err("UNSUPPORTED_METHOD_COMBINATION",
                         f"{v.interest_method} interest cannot be combined with {', '.join(bad)}",
                         f"ការប្រាក់ {v.interest_method} មិនអាចផ្សំជាមួយ {', '.join(bad)} បានទេ", "amortisations"))
    disb = v.disbursement or {}
    if disb.get("tranches_allowed") and int(disb.get("max_tranches") or 0) < 2:
        errs.append(_err("ERR_VALIDATION_FAILED", "Allow at least 2 tranches, or switch tranches off", "សូមអនុញ្ញាតយ៉ាងហោចណាស់ ២ ដំណាក់កាល", "disbursement"))
    if v.rate_type == "VARIABLE" and not v.rate_index:
        errs.append(_err("ERR_VALIDATION_FAILED", "A variable rate needs an index and margin", "អត្រាអថេរត្រូវមានសន្ទស្សន៍ និងរឹម", "rate_index"))
    if any(g != "NONE" for g in v.grace_types) and v.max_grace_periods < 1:
        errs.append(_err("ERR_VALIDATION_FAILED", "Set the maximum grace periods", "កំណត់រយៈពេលអនុគ្រោះអតិបរមា", "max_grace_periods"))
    return errs


def _raise_if(errs: list[dict]) -> None:
    if not errs:
        return
    combo = next((e for e in errs if e["code"] == "UNSUPPORTED_METHOD_COMBINATION"), None)
    if combo:
        raise unprocessable("UNSUPPORTED_METHOD_COMBINATION", combo["message"], combo["message_km"], errs)
    raise unprocessable("ERR_VALIDATION_FAILED", "The product version has errors", "កំណែផលិតផលមានកំហុស", errs)


def _version(v: LoanProductVersion, names: dict) -> dict:
    return {
        "id": str(v.id), "product_id": str(v.product_id), "version_no": v.version_no, "status": v.status,
        "effective_from": v.effective_from.isoformat(), "change_summary": v.change_summary,
        "limits": v.limits, "min_term": v.min_term, "max_term": v.max_term,
        "interest_method": v.interest_method, "rate_type": v.rate_type, "rate_unit": v.rate_unit,
        "default_rate": str(v.default_rate), "min_rate": str(v.min_rate), "max_rate": str(v.max_rate),
        "rate_index": v.rate_index, "rate_margin": str(v.rate_margin) if v.rate_margin is not None else None,
        "day_count": v.day_count, "frequencies": v.frequencies, "amortisations": v.amortisations,
        "grace_types": v.grace_types, "max_grace_periods": v.max_grace_periods, "business_day_rule": v.business_day_rule,
        "khr_rounding_increment": str(v.khr_rounding_increment) if v.khr_rounding_increment is not None else None,
        "fees": v.fees, "penalty": v.penalty, "collateral": v.collateral, "guarantor": v.guarantor,
        "eligibility": v.eligibility, "approval_matrix": v.approval_matrix, "required_documents": v.required_documents,
        "early_repayment": v.early_repayment, "rescheduling": v.rescheduling, "delinquency": v.delinquency,
        "disbursement": v.disbursement or {},
        "created_by": names.get(v.created_by), "submitted_by": names.get(v.submitted_by),
        "submitted_at": v.submitted_at.isoformat() if v.submitted_at else None,
        "decided_by": names.get(v.decided_by), "decided_at": v.decided_at.isoformat() if v.decided_at else None,
        "decision_reason": v.decision_reason, "row_version": v.row_version,
        "created_by_id": str(v.created_by) if v.created_by else None,
        "submitted_by_id": str(v.submitted_by) if v.submitted_by else None,
        "validation": validate_version(v),
    }


def current_version(p: LoanProduct, on: Optional[date] = None) -> Optional[LoanProductVersion]:
    """The version in force on a date: highest approved version whose effective date has arrived."""
    on = on or date.today()
    live = [v for v in p.versions if v.status in ("ACTIVE", "SUPERSEDED") and v.effective_from <= on]
    return max(live, key=lambda v: v.version_no) if live else None


def _product(p: LoanProduct, names: dict, full: bool = False) -> dict:
    cur = current_version(p)
    pending = next((v for v in p.versions if v.status in ("DRAFT", "PENDING_APPROVAL")), None)
    out = {"id": str(p.id), "code": p.code, "name_en": p.name_en, "name_km": p.name_km, "description": p.description,
           "product_type": p.product_type, "status": p.status, "retired_reason": p.retired_reason,
           "current_version": _version(cur, names) if cur else None,
           "open_version": {"id": str(pending.id), "version_no": pending.version_no, "status": pending.status} if pending else None,
           "version_count": len(p.versions)}
    if full:
        out["versions"] = [_version(v, names) for v in p.versions]
    return out


async def _names(db: AsyncSession) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


async def _load(db: AsyncSession, product_id: uuid.UUID) -> LoanProduct:
    p = (await db.execute(select(LoanProduct).options(selectinload(LoanProduct.versions)).where(LoanProduct.id == product_id))).scalar_one_or_none()
    if not p:
        raise not_found("Loan product")
    return p


def _find_version(p: LoanProduct, version_id: uuid.UUID) -> LoanProductVersion:
    v = next((x for x in p.versions if x.id == version_id), None)
    if not v:
        raise not_found("Product version")
    return v


def _apply_body(v: LoanProductVersion, body: VersionBody) -> None:
    data = body.model_dump(mode="json", exclude={"row_version"})
    for k, val in data.items():
        if k in ("default_rate", "min_rate", "max_rate", "rate_margin", "khr_rounding_increment"):
            val = Decimal(str(val)) if val is not None else None
        if k == "effective_from":
            val = date.fromisoformat(val)
        setattr(v, k, val)


async def _audit(db, request, user, action, entity_id, old=None, new=None, reason=None, entity="LoanProduct"):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=entity_id,
                           old_values=old, new_values=new, reason=reason)


# ----------------------------------------------------------------------------- products
@router.get("/loan-products")
async def list_products(
    include_retired: bool = True,
    current_user: CurrentUser = Depends(require_permission("products", "view")),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(LoanProduct).options(selectinload(LoanProduct.versions)).order_by(LoanProduct.code)
    if not include_retired:
        stmt = stmt.where(LoanProduct.status == "ACTIVE")
    names = await _names(db)
    rows = (await db.execute(stmt)).scalars().all()
    return ok([_product(p, names) for p in rows], total=len(rows))


@router.post("/loan-products", status_code=201)
async def create_product(payload: ProductCreate, request: Request,
                         current_user: CurrentUser = Depends(require_permission("products", "create")),
                         db: AsyncSession = Depends(get_db)):
    if payload.product_type not in PRODUCT_TYPES:
        raise unprocessable("ERR_VALIDATION_FAILED", f"product_type must be one of {', '.join(PRODUCT_TYPES)}")
    if (await db.execute(select(LoanProduct).where(LoanProduct.code == payload.code))).scalar_one_or_none():
        raise conflict("ERR_DUPLICATE", f"Product code {payload.code} already exists", f"លេខកូដផលិតផល {payload.code} មានរួចហើយ")
    _raise_if(validate_version(payload.version))
    p = LoanProduct(code=payload.code, name_en=payload.name_en, name_km=payload.name_km, description=payload.description,
                    product_type=payload.product_type, status="ACTIVE", created_by=current_user.id)
    v = LoanProductVersion(version_no=1, status="DRAFT", created_by=current_user.id)
    _apply_body(v, payload.version)
    p.versions = [v]
    db.add(p)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", str(p.id), new={"code": p.code, "version_no": 1})
    await db.commit()
    return ok(_product(await _load(db, p.id), await _names(db), full=True))


@router.get("/loan-products/{product_id}")
async def get_product(product_id: uuid.UUID,
                      current_user: CurrentUser = Depends(require_permission("products", "view")),
                      db: AsyncSession = Depends(get_db)):
    return ok(_product(await _load(db, product_id), await _names(db), full=True))


@router.patch("/loan-products/{product_id}")
async def update_product(product_id: uuid.UUID, payload: ProductPatch, request: Request,
                         current_user: CurrentUser = Depends(require_permission("products", "update")),
                         db: AsyncSession = Depends(get_db)):
    """Names and description only; every lending parameter changes through a new version."""
    p = await _load(db, product_id)
    old = {"name_en": p.name_en, "name_km": p.name_km, "description": p.description}
    for k, val in payload.model_dump(exclude_unset=True).items():
        setattr(p, k, val)
    await _audit(db, request, current_user, "UPDATE", str(p.id), old=old, new=payload.model_dump(exclude_unset=True))
    await db.commit()
    return ok(_product(await _load(db, p.id), await _names(db), full=True))


@router.post("/loan-products/{product_id}/retire")
async def retire_product(product_id: uuid.UUID, payload: RetireBody, request: Request,
                         current_user: CurrentUser = Depends(require_permission("products", "cancel")),
                         db: AsyncSession = Depends(get_db)):
    """Alternative flow A1: a retired product takes no new applications; existing loans keep their terms."""
    p = await _load(db, product_id)
    if p.status == "RETIRED":
        raise conflict("INVALID_STATUS_TRANSITION", "Product is already retired", "ផលិតផលត្រូវបានបញ្ឈប់រួចហើយ")
    p.status, p.retired_reason = "RETIRED", payload.reason
    await _audit(db, request, current_user, "RETIRE", str(p.id), reason=payload.reason)
    await db.commit()
    return ok(_product(await _load(db, p.id), await _names(db), full=True))


# ----------------------------------------------------------------------------- versions
@router.post("/loan-products/{product_id}/versions", status_code=201)
async def new_version(product_id: uuid.UUID, request: Request,
                      current_user: CurrentUser = Depends(require_permission("products", "create")),
                      db: AsyncSession = Depends(get_db)):
    """A2: a new draft copied from the latest version; applies to future applications only."""
    p = await _load(db, product_id)
    if p.status == "RETIRED":
        raise conflict("PRODUCT_RETIRED", "A retired product cannot get new versions", "ផលិតផលដែលបានបញ្ឈប់មិនអាចមានកំណែថ្មីបានទេ")
    if any(v.status in ("DRAFT", "PENDING_APPROVAL") for v in p.versions):
        raise conflict("OPEN_VERSION_EXISTS", "Finish or withdraw the open draft first", "សូមបញ្ចប់សេចក្តីព្រាងដែលកំពុងបើកជាមុនសិន")
    src = p.versions[0]
    v = LoanProductVersion(version_no=src.version_no + 1, status="DRAFT", created_by=current_user.id)
    for col in LoanProductVersion.__table__.columns.keys():
        if col in ("id", "version_no", "status", "created_at", "updated_at", "created_by", "submitted_by", "submitted_at",
                   "decided_by", "decided_at", "decision_reason", "row_version", "product_id", "change_summary"):
            continue
        setattr(v, col, getattr(src, col))
    v.effective_from = max(date.today(), src.effective_from)
    p.versions.append(v)
    await db.flush()
    await _audit(db, request, current_user, "NEW_VERSION", str(p.id), new={"version_no": v.version_no})
    await db.commit()
    return ok(_version(v, await _names(db)))


@router.put("/loan-products/{product_id}/versions/{version_id}")
async def edit_version(product_id: uuid.UUID, version_id: uuid.UUID, payload: VersionPatch, request: Request,
                       current_user: CurrentUser = Depends(require_permission("products", "update")),
                       db: AsyncSession = Depends(get_db)):
    p = await _load(db, product_id)
    v = _find_version(p, version_id)
    if v.status != "DRAFT":
        # BR-PRD-002: active versions are immutable.
        raise conflict("VERSION_IMMUTABLE", f"A {v.status} version cannot be edited; create a new version",
                       "កំណែនេះមិនអាចកែប្រែបានទេ សូមបង្កើតកំណែថ្មី", {"status": v.status})
    if v.row_version != payload.row_version:
        raise conflict("STALE_VERSION", "This version was changed by someone else. Reload and try again.",
                       "កំណែនេះត្រូវបានកែប្រែដោយអ្នកផ្សេង", {"current": v.row_version})
    _apply_body(v, payload)
    v.row_version += 1
    await _audit(db, request, current_user, "EDIT_VERSION", str(p.id), new={"version_no": v.version_no})
    await db.commit()
    return ok(_version(v, await _names(db)))


@router.post("/loan-products/{product_id}/versions/{version_id}/submit")
async def submit_version(product_id: uuid.UUID, version_id: uuid.UUID, request: Request,
                         current_user: CurrentUser = Depends(require_permission("products", "update")),
                         db: AsyncSession = Depends(get_db)):
    p = await _load(db, product_id)
    v = _find_version(p, version_id)
    assert_transition(VERSION_TRANSITIONS, v.status, "PENDING_APPROVAL", "Product version")
    _raise_if(validate_version(v))
    if v.effective_from < date.today():
        raise unprocessable("ERR_VALIDATION_FAILED", "Effective date cannot be in the past", "កាលបរិច្ឆេទមានប្រសិទ្ធភាពមិនអាចជាអតីតកាល",
                            [{"field": "effective_from", "message": "Past date"}])
    v.status, v.submitted_by, v.submitted_at = "PENDING_APPROVAL", current_user.id, datetime.now(timezone.utc)
    v.row_version += 1
    await _audit(db, request, current_user, "SUBMIT_VERSION", str(p.id), new={"version_no": v.version_no})
    await db.commit()
    return ok(_version(v, await _names(db)))


@router.post("/loan-products/{product_id}/versions/{version_id}/withdraw")
async def withdraw_version(product_id: uuid.UUID, version_id: uuid.UUID, request: Request,
                           current_user: CurrentUser = Depends(require_permission("products", "update")),
                           db: AsyncSession = Depends(get_db)):
    p = await _load(db, product_id)
    v = _find_version(p, version_id)
    target = "DRAFT"
    assert_transition(VERSION_TRANSITIONS, v.status, target, "Product version")
    v.status = target
    v.row_version += 1
    await _audit(db, request, current_user, "WITHDRAW_VERSION", str(p.id), new={"version_no": v.version_no})
    await db.commit()
    return ok(_version(v, await _names(db)))


def _no_self_approval(v: LoanProductVersion, user: CurrentUser) -> None:
    """FR-PRD-009: approval by a second user — neither the drafter nor the submitter."""
    if user.id in (v.created_by, v.submitted_by):
        raise AppException(403, "SOD_VIOLATION", "A product version must be approved by a second user",
                           "កំណែផលិតផលត្រូវតែអនុម័តដោយអ្នកប្រើទីពីរ")


@router.post("/loan-products/{product_id}/versions/{version_id}/approve")
async def approve_version(product_id: uuid.UUID, version_id: uuid.UUID, payload: Decision, request: Request,
                          current_user: CurrentUser = Depends(require_permission("products", "approve")),
                          db: AsyncSession = Depends(get_db)):
    p = await _load(db, product_id)
    v = _find_version(p, version_id)
    assert_transition(VERSION_TRANSITIONS, v.status, "ACTIVE", "Product version")
    _no_self_approval(v, current_user)
    _raise_if(validate_version(v))
    for other in p.versions:
        if other.status == "ACTIVE" and other.id != v.id:
            other.status = "SUPERSEDED"
    v.status, v.decided_by, v.decided_at, v.decision_reason = "ACTIVE", current_user.id, datetime.now(timezone.utc), payload.reason
    v.row_version += 1
    await _audit(db, request, current_user, "APPROVE_VERSION", str(p.id), new={"version_no": v.version_no,
                 "effective_from": v.effective_from.isoformat()}, reason=payload.reason)
    await db.commit()
    return ok(_version(v, await _names(db)))


@router.post("/loan-products/{product_id}/versions/{version_id}/reject")
async def reject_version(product_id: uuid.UUID, version_id: uuid.UUID, payload: Decision, request: Request,
                         current_user: CurrentUser = Depends(require_permission("products", "reject")),
                         db: AsyncSession = Depends(get_db)):
    p = await _load(db, product_id)
    v = _find_version(p, version_id)
    assert_transition(VERSION_TRANSITIONS, v.status, "REJECTED", "Product version")
    _no_self_approval(v, current_user)
    if not payload.reason:
        raise unprocessable("ERR_VALIDATION_FAILED", "A reason is required", "តម្រូវឱ្យមានមូលហេតុ", [{"field": "reason", "message": "Required"}])
    v.status, v.decided_by, v.decided_at, v.decision_reason = "REJECTED", current_user.id, datetime.now(timezone.utc), payload.reason
    v.row_version += 1
    await _audit(db, request, current_user, "REJECT_VERSION", str(p.id), new={"version_no": v.version_no}, reason=payload.reason)
    await db.commit()
    return ok(_version(v, await _names(db)))


@router.post("/loan-products/{product_id}/versions/{version_id}/revise")
async def revise_rejected(product_id: uuid.UUID, version_id: uuid.UUID, request: Request,
                          current_user: CurrentUser = Depends(require_permission("products", "update")),
                          db: AsyncSession = Depends(get_db)):
    p = await _load(db, product_id)
    v = _find_version(p, version_id)
    assert_transition(VERSION_TRANSITIONS, v.status, "DRAFT", "Product version")
    v.status = "DRAFT"
    v.row_version += 1
    await _audit(db, request, current_user, "REVISE_VERSION", str(p.id), new={"version_no": v.version_no})
    await db.commit()
    return ok(_version(v, await _names(db)))


# ----------------------------------------------------------------------------- schedule preview (FR-PRD-011, CALC)
def _schedule_json(s: Schedule) -> dict:
    return {
        "installments": [{"no": r.no, "due_date": r.due_date.isoformat(), "payment_due_date": r.payment_due_date.isoformat(),
                          "days": r.days, "opening": str(r.opening), "principal": str(r.principal),
                          "interest": str(r.interest), "total": str(r.total), "closing": str(r.closing)}
                         for r in s.installments],
        "total_principal": str(s.total_principal), "total_interest": str(s.total_interest),
        "total_payment": str(s.total_payment), "regular_installment": str(s.regular_installment),
        "maturity_date": s.maturity_date.isoformat(), "effective_rate_per_period": str(s.effective_rate_per_period),
        "effective_rate_nominal_annual": str(s.effective_rate_nominal_annual), "engine_version": s.engine_version,
        "warnings": s.warnings,
    }


async def run_preview(db: AsyncSession, body: PreviewBody, user: CurrentUser) -> dict:
    policy: list[dict] = []
    version: Optional[LoanProductVersion] = None
    if body.product_version_id:
        version = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == body.product_version_id))).scalar_one_or_none()
        if not version:
            raise not_found("Product version")
    method = body.interest_method or (version.interest_method if version else None)
    amort = body.amortisation or (version.amortisations[0] if version else None)
    day_count = body.day_count or (version.day_count if version else None)
    freq = body.frequency or (version.frequencies[0] if version else None)
    if not (method and amort and day_count and freq):
        raise unprocessable("ERR_VALIDATION_FAILED", "Choose a product or give method, amortisation, day count and frequency",
                            "សូមជ្រើសរើសផលិតផល ឬបញ្ចូលវិធីសាស្ត្រ")
    rate_unit = body.rate_unit if body.annual_rate is not None else (version.rate_unit if version else "ANNUAL")
    rate = body.annual_rate if body.annual_rate is not None else (Decimal(version.default_rate) if version else None)
    if rate is None:
        raise unprocessable("ERR_VALIDATION_FAILED", "Interest rate is required", "តម្រូវឱ្យមានអត្រាការប្រាក់")
    annual = rate * 12 if rate_unit == "MONTHLY" else rate
    increment = body.rounding_increment
    if increment is None and version and body.currency == "KHR" and version.khr_rounding_increment:
        increment = Decimal(version.khr_rounding_increment)

    if version:
        def note(code, msg, km):
            policy.append({"code": code, "message": msg, "message_km": km})
        lim = (version.limits or {}).get(body.currency)
        if not lim:
            note("CURRENCY_NOT_PERMITTED", f"{body.currency} is not permitted by this product", f"ផលិតផលនេះមិនអនុញ្ញាត {body.currency}")
        elif not (Decimal(str(lim["min"])) <= body.principal <= Decimal(str(lim["max"]))):
            note("PRINCIPAL_OUT_OF_RANGE", f"Principal must be {lim['min']}–{lim['max']} {body.currency}",
                 f"ប្រាក់ដើមត្រូវស្ថិតចន្លោះ {lim['min']}–{lim['max']} {body.currency}")
        if not (version.min_term <= body.term <= version.max_term):
            note("TERM_OUT_OF_RANGE", f"Term must be {version.min_term}–{version.max_term}",
                 f"រយៈពេលត្រូវស្ថិតចន្លោះ {version.min_term}–{version.max_term}")
        r_cmp = rate if rate_unit == version.rate_unit else (rate * 12 if version.rate_unit == "ANNUAL" else rate / 12)
        if not (Decimal(version.min_rate) <= r_cmp <= Decimal(version.max_rate)):
            note("RATE_OUT_OF_RANGE", f"Rate must be {version.min_rate}–{version.max_rate} % ({version.rate_unit.lower()})",
                 f"អត្រាត្រូវស្ថិតចន្លោះ {version.min_rate}–{version.max_rate} %")
        if amort not in version.amortisations:
            note("METHOD_NOT_PERMITTED", f"{amort} is not enabled for this product", f"{amort} មិនត្រូវបានបើកសម្រាប់ផលិតផលនេះ")
        if freq not in version.frequencies:
            note("FREQUENCY_NOT_PERMITTED", f"{freq} is not enabled for this product", f"{freq} មិនត្រូវបានបើកសម្រាប់ផលិតផលនេះ")
        if body.grace_periods and (body.grace_type not in version.grace_types or body.grace_periods > version.max_grace_periods):
            note("GRACE_NOT_PERMITTED", "Requested grace exceeds the product rule", "រយៈពេលអនុគ្រោះលើសច្បាប់ផលិតផល")

    terms = Terms(principal=body.principal, currency=body.currency, annual_rate=annual, interest_method=method,
                  amortisation=amort, day_count=day_count, frequency=freq, term=body.term,
                  disbursement_date=body.disbursement_date, first_due_date=body.first_due_date,
                  grace_type=body.grace_type, grace_periods=body.grace_periods, rounding_increment=increment)

    cal_code = body.calendar_code
    if not cal_code and user.branch_id:
        br = (await db.execute(select(Branch).where(Branch.id == user.branch_id))).scalar_one_or_none()
        cal_code = br.calendar_code if br else None
    cal = await load_calendar(db, cal_code)
    try:
        sched = generate_schedule(terms, holidays=cal.holidays.keys(), weekend=cal.weekend_days)
    except EngineError as e:
        raise unprocessable(e.code, e.message, e.message)
    rule = version.business_day_rule if version else "FOLLOWING"
    if rule != "FOLLOWING":
        for r in sched.installments:
            r.payment_due_date = cal.roll(r.due_date, rule)
    # AT-ORG-01: holidays are never assumed — a year without a confirmed calendar is flagged.
    missing = cal.missing_years([r.due_date for r in sched.installments])
    if missing:
        sched.warnings.append("HOLIDAY_CALENDAR_MISSING")
    out = _schedule_json(sched)
    out["holiday_calendar"] = {"code": cal.code, "missing_years": missing}
    out["policy_exceptions"] = policy
    out["inputs"] = {"principal": str(body.principal), "currency": body.currency, "annual_rate": str(annual),
                     "interest_method": method, "amortisation": amort, "day_count": day_count, "frequency": freq,
                     "term": body.term, "rounding_increment": str(increment) if increment else None,
                     "business_day_rule": rule}
    return out


@router.post("/calculations/schedule-preview")
async def schedule_preview(payload: PreviewBody,
                           current_user: CurrentUser = Depends(require_permission("calculator", "view")),
                           db: AsyncSession = Depends(get_db)):
    """FR-CALC-001..008: stateless; nothing is stored."""
    return ok(await run_preview(db, payload, current_user))


@router.post("/loan-products/{product_id}/versions/{version_id}/preview")
async def version_preview(product_id: uuid.UUID, version_id: uuid.UUID, payload: PreviewBody,
                          current_user: CurrentUser = Depends(require_permission("products", "view")),
                          db: AsyncSession = Depends(get_db)):
    """FR-PRD-011: test schedule from any version, including drafts."""
    p = await _load(db, product_id)
    _find_version(p, version_id)
    payload.product_version_id = version_id
    return ok(await run_preview(db, payload, current_user))
