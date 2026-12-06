"""BOR module: borrower register — LMS-SRS-001 §6.4 (FR-BOR-001..013, AT-BOR-01, AT-BOR-02)."""
from datetime import date, datetime, timezone
from decimal import Decimal
import re
from typing import Any, List, Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import crypto
from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, forbidden, not_found, unprocessable
from app.models.auth import AuditLog, Branch, User
from app.models.borrowers import (
    BORROWER_TRANSITIONS, ID_TYPES, Borrower, BorrowerContact, BorrowerIncome, BorrowerLiability, BorrowerNote,
)
from app.models.documents import Document
from app.schemas.common import ok
from app.services.common import apply_sort, assert_transition, get_system_settings, next_document_number, paginate, record_audit_log

router = APIRouter(prefix="/borrowers", tags=["Borrowers"])

PHONE_RE = re.compile(r"^0[1-9][0-9]{7,8}$")
ADDRESS_KEYS = ("house", "street", "village", "commune", "district", "province")


def normalise_phone(v: Optional[str]) -> Optional[str]:
    """'+855 12 345 678' and '012 345 678' are stored as '012345678'."""
    if v is None or v == "":
        return None
    s = re.sub(r"[\s\-().]", "", v)
    if s.startswith("+855"):
        s = "0" + s[4:]
    elif s.startswith("855") and len(s) >= 11:
        s = "0" + s[3:]
    if not PHONE_RE.match(s):
        raise ValueError("Cambodian phone number expected, e.g. 012 345 678 or +855 12 345 678")
    return s


# ----------------------------------------------------------------------------- schemas
class Address(BaseModel):
    house: Optional[str] = None
    street: Optional[str] = None
    village: Optional[str] = None
    commune: Optional[str] = None
    district: Optional[str] = None
    province: Optional[str] = None
    house_km: Optional[str] = None
    street_km: Optional[str] = None
    village_km: Optional[str] = None
    commune_km: Optional[str] = None
    district_km: Optional[str] = None
    province_km: Optional[str] = None


class ContactIn(BaseModel):
    kind: Literal["EMERGENCY", "REPRESENTATIVE"]
    name: str = Field(..., min_length=2, max_length=160)
    relationship: str = Field(..., min_length=2, max_length=60)
    phone: str
    position: Optional[str] = None
    id_number: Optional[str] = Field(None, max_length=40)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return normalise_phone(v)


class IncomeIn(BaseModel):
    source: str = Field(..., min_length=2, max_length=120)
    amount: Decimal = Field(..., gt=0)
    currency: Literal["USD", "KHR"] = "USD"
    frequency: Literal["MONTHLY", "WEEKLY", "ANNUAL", "SEASONAL"] = "MONTHLY"
    evidence: Optional[str] = Field(None, max_length=160)


class LiabilityIn(BaseModel):
    lender: str = Field(..., min_length=2, max_length=160)
    outstanding: Decimal = Field(..., ge=0)
    installment: Decimal = Field(..., ge=0)
    currency: Literal["USD", "KHR"] = "USD"
    frequency: Literal["MONTHLY", "WEEKLY"] = "MONTHLY"


class BorrowerBase(BaseModel):
    name_en: Optional[str] = Field(None, max_length=160)
    name_km: Optional[str] = Field(None, max_length=160)
    trading_name: Optional[str] = Field(None, max_length=160)
    date_of_birth: Optional[date] = None
    gender: Optional[Literal["MALE", "FEMALE", "OTHER"]] = None
    preferred_lang: Optional[Literal["en", "km"]] = None
    phone: Optional[str] = None
    phone_alt: Optional[str] = None
    email: Optional[EmailStr] = None
    address: Optional[Address] = None
    occupation: Optional[str] = Field(None, max_length=120)
    employer: Optional[str] = Field(None, max_length=160)
    business_activity: Optional[str] = Field(None, max_length=160)
    registration_no: Optional[str] = Field(None, max_length=60)
    tax_id: Optional[str] = Field(None, max_length=60)
    id_type: Optional[str] = None
    id_number: Optional[str] = Field(None, max_length=40)
    id_issue_date: Optional[date] = None
    id_expiry_date: Optional[date] = None

    @field_validator("phone", "phone_alt")
    @classmethod
    def _phones(cls, v):
        return normalise_phone(v)

    @field_validator("id_type")
    @classmethod
    def _idtype(cls, v):
        if v is not None and v not in ID_TYPES:
            raise ValueError(f"id_type must be one of {', '.join(ID_TYPES)}")
        return v


class BorrowerCreate(BorrowerBase):
    borrower_type: Literal["INDIVIDUAL", "BUSINESS"]
    branch_id: Optional[uuid.UUID] = None
    contacts: List[ContactIn] = Field(default_factory=list)
    # FR-BOR-008: what to do when duplicate rules match
    duplicate_action: Optional[Literal["REQUEST_REVIEW", "CONFIRM_DISTINCT"]] = None
    duplicate_reason: Optional[str] = Field(None, max_length=500)


class BorrowerUpdate(BorrowerBase):
    row_version: int
    duplicate_action: Optional[Literal["REQUEST_REVIEW", "CONFIRM_DISTINCT"]] = None
    duplicate_reason: Optional[str] = Field(None, max_length=500)


class StatusChange(BaseModel):
    status: Literal["PROSPECT", "ACTIVE", "INACTIVE", "BLACKLISTED", "DECEASED"]
    reason: str = Field(..., min_length=3, max_length=500)


class DuplicateDecision(BaseModel):
    decision: Literal["CONFIRM_DISTINCT", "REJECT"]
    reason: str = Field(..., min_length=3, max_length=500)


class NoteIn(BaseModel):
    kind: Literal["NOTE", "COMPLAINT", "DISPUTE"] = "NOTE"
    body: str = Field(..., min_length=2, max_length=4000)


class ResolveIn(BaseModel):
    resolution: str = Field(..., min_length=3, max_length=2000)


# ----------------------------------------------------------------------------- helpers
def _can_see_full_id(user: CurrentUser) -> bool:
    """BR-SEC-004: full identification only for roles that maintain borrowers."""
    return user.has_permission("borrowers", "update")


def _mandatory_errors(b: Borrower, contacts: list[BorrowerContact]) -> list[dict]:
    """BR-BOR-001 mandatory fields by borrower type (SRS §6.4 table)."""
    errs: list[dict] = []

    def need(field: str, ok_: Any, msg: str, msg_km: str):
        if not ok_:
            errs.append({"field": field, "message": msg, "message_km": msg_km})

    addr = b.address or {}
    need("name_en", b.name_en, "Name (EN) is required", "តម្រូវឱ្យមានឈ្មោះ (អង់គ្លេស)")
    need("phone", b.phone, "At least one phone number is required", "តម្រូវឱ្យមានលេខទូរស័ព្ទយ៉ាងហោចណាស់មួយ")
    need("address", all(addr.get(k) for k in ("village", "commune", "district", "province")),
         "Address needs village, commune/sangkat, district/khan and province/city",
         "អាសយដ្ឋានត្រូវមានភូមិ ឃុំ/សង្កាត់ ស្រុក/ខណ្ឌ និងខេត្ត/រាជធានី")
    if b.borrower_type == "INDIVIDUAL":
        need("id_number", b.id_type and b.id_number_hash, "Identification type and number are required",
             "តម្រូវឱ្យមានប្រភេទ និងលេខអត្តសញ្ញាណ")
    else:
        need("registration_no", b.registration_no, "Registration number is required", "តម្រូវឱ្យមានលេខចុះបញ្ជី")
        need("business_activity", b.business_activity, "Business activity is required", "តម្រូវឱ្យមានសកម្មភាពអាជីវកម្ម")
        reps = [c for c in contacts if c.kind == "REPRESENTATIVE"]
        need("contacts", reps, "At least one authorised representative is required",
             "តម្រូវឱ្យមានអ្នកតំណាងស្របច្បាប់យ៉ាងហោចណាស់ម្នាក់")
        need("contacts", all(c.id_last4 for c in reps), "Representative identification is required",
             "តម្រូវឱ្យមានអត្តសញ្ញាណអ្នកតំណាង")
    return errs


async def find_duplicates(db: AsyncSession, b: Borrower) -> list[dict]:
    """FR-BOR-008 rules: ID number, phone, name + date of birth, registration number. Across all branches."""
    conds = []
    if b.id_number_hash:
        conds.append(("ID_NUMBER", Borrower.id_number_hash == b.id_number_hash))
    phones = [p for p in (b.phone, b.phone_alt) if p]
    if phones:
        conds.append(("PHONE", or_(Borrower.phone.in_(phones), Borrower.phone_alt.in_(phones))))
    if b.name_en and b.date_of_birth:
        conds.append(("NAME_DOB", (Borrower.name_en.ilike(b.name_en.strip())) & (Borrower.date_of_birth == b.date_of_birth)))
    if b.registration_no:
        conds.append(("REGISTRATION_NO", Borrower.registration_no.ilike(b.registration_no.strip())))
    found: dict[uuid.UUID, dict] = {}
    for rule, cond in conds:
        stmt = select(Borrower).where(cond)
        if b.id is not None:
            stmt = stmt.where(Borrower.id != b.id)
        for m in (await db.execute(stmt)).scalars().all():
            entry = found.setdefault(m.id, {"id": str(m.id), "customer_code": m.customer_code, "name_en": m.name_en,
                                            "name_km": m.name_km, "status": m.status, "rules": []})
            entry["rules"].append(rule)
    return list(found.values())


def _set_id(b: Borrower, id_number: Optional[str]) -> None:
    if id_number is None:
        return
    norm = crypto.normalise_id(id_number)
    if not norm:
        b.id_number_enc = b.id_number_hash = b.id_last4 = None
        return
    b.id_number_enc = crypto.encrypt(norm)
    b.id_number_hash = crypto.search_hash(norm)
    b.id_last4 = norm[-4:]


def _apply(b: Borrower, payload: BorrowerBase) -> None:
    data = payload.model_dump(exclude_unset=True, exclude={"id_number", "contacts", "duplicate_action", "duplicate_reason",
                                                           "row_version", "borrower_type", "branch_id", "address"})
    for k, v in data.items():
        setattr(b, k, v.strip() if isinstance(v, str) else v)
    if payload.address is not None:
        b.address = {k: v for k, v in payload.address.model_dump().items() if v}
    if "id_number" in payload.model_fields_set:
        _set_id(b, payload.id_number)


def _contact(c: BorrowerContact) -> dict:
    return {"id": str(c.id), "kind": c.kind, "name": c.name, "relationship": c.relationship_, "phone": c.phone,
            "position": c.position, "id_masked": crypto.mask(c.id_last4)}


def _summary(b: Borrower, branches: dict) -> dict:
    br = branches.get(b.branch_id)
    return {
        "id": str(b.id), "customer_code": b.customer_code, "borrower_type": b.borrower_type,
        "name_en": b.name_en, "name_km": b.name_km, "trading_name": b.trading_name, "phone": b.phone,
        "status": b.status, "branch_id": str(b.branch_id), "branch_code": br.code if br else None,
        "branch_name_en": br.name_en if br else None, "id_type": b.id_type, "id_masked": crypto.mask(b.id_last4),
        "duplicate_review": b.duplicate_review, "created_at": b.created_at.isoformat(),
    }


async def _branches(db: AsyncSession) -> dict:
    return {x.id: x for x in (await db.execute(select(Branch))).scalars().all()}


async def _load(db: AsyncSession, borrower_id: uuid.UUID, user: CurrentUser) -> Borrower:
    b = (await db.execute(
        select(Borrower).options(selectinload(Borrower.incomes), selectinload(Borrower.liabilities),
                                 selectinload(Borrower.contacts), selectinload(Borrower.notes))
        .where(Borrower.id == borrower_id)
    )).scalar_one_or_none()
    if not b:
        raise not_found("Borrower")
    ensure_in_scope(user, b.branch_id, "Borrower")
    return b


async def _detail(db: AsyncSession, b: Borrower, user: CurrentUser) -> dict:
    branches = await _branches(db)
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    d = _summary(b, branches)
    total_income_usd = Decimal("0")
    s = await get_system_settings(db)
    rate = Decimal(s.exchange_rate_khr or 4000)
    factor = {"MONTHLY": Decimal(1), "WEEKLY": Decimal(52) / Decimal(12), "ANNUAL": Decimal(1) / Decimal(12),
              "SEASONAL": Decimal(1) / Decimal(12)}
    for i in b.incomes:
        amt = i.amount if i.currency == "USD" else i.amount / rate
        total_income_usd += amt * factor.get(i.frequency, Decimal(1))
    total_inst_usd = sum(((l.installment if l.currency == "USD" else l.installment / rate)
                          * (Decimal(52) / Decimal(12) if l.frequency == "WEEKLY" else Decimal(1)) for l in b.liabilities),
                         Decimal("0"))
    d.update({
        "date_of_birth": b.date_of_birth.isoformat() if b.date_of_birth else None,
        "gender": b.gender, "preferred_lang": b.preferred_lang, "phone_alt": b.phone_alt, "email": b.email,
        "address": b.address or {}, "occupation": b.occupation, "employer": b.employer,
        "business_activity": b.business_activity, "registration_no": b.registration_no, "tax_id": b.tax_id,
        "id_issue_date": b.id_issue_date.isoformat() if b.id_issue_date else None,
        "id_expiry_date": b.id_expiry_date.isoformat() if b.id_expiry_date else None,
        "id_expired": bool(b.id_expiry_date and b.id_expiry_date < date.today()),
        "status_reason": b.status_reason,
        "duplicate_matches": b.duplicate_matches, "duplicate_review_reason": b.duplicate_review_reason,
        "duplicate_reviewed_by": names.get(b.duplicate_reviewed_by),
        "row_version": b.row_version, "created_by": names.get(b.created_by),
        "incomes": [{"id": str(i.id), "source": i.source, "amount": str(i.amount), "currency": i.currency,
                     "frequency": i.frequency, "evidence": i.evidence} for i in b.incomes],
        "liabilities": [{"id": str(l.id), "lender": l.lender, "outstanding": str(l.outstanding),
                         "installment": str(l.installment), "currency": l.currency, "frequency": l.frequency}
                        for l in b.liabilities],
        "monthly_income_usd": str(total_income_usd.quantize(Decimal("0.01"))),
        "monthly_installments_usd": str(Decimal(total_inst_usd).quantize(Decimal("0.01"))),
        "contacts": [_contact(c) for c in b.contacts],
        "can_view_full_id": _can_see_full_id(user),
    })
    # BR-SEC-004 / FR-BOR-012: internal notes and complaints only for roles that maintain borrowers.
    if user.has_permission("borrowers", "update"):
        d["notes"] = [{"id": str(n.id), "kind": n.kind, "body": n.body, "status": n.status, "resolution": n.resolution,
                       "created_by": names.get(n.created_by), "created_at": n.created_at.isoformat(),
                       "resolved_by": names.get(n.resolved_by),
                       "resolved_at": n.resolved_at.isoformat() if n.resolved_at else None} for n in b.notes]
    # AT-BOR-02: documents are not listed for roles without document access.
    if user.has_permission("documents", "view"):
        docs = (await db.execute(select(Document).options(selectinload(Document.category))
                                 .where(Document.entity_type == "BORROWER", Document.entity_id == b.id)
                                 .order_by(Document.created_at.desc()))).scalars().all()
        d["documents"] = [{"id": str(x.id), "title": x.title, "category_code": x.category.code,
                           "category_name_en": x.category.name_en, "classification": x.category.classification,
                           "current_version": x.current_version, "created_at": x.created_at.isoformat()} for x in docs]
    return d


async def _audit(db, request, user, action, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type="Borrower", entity_id=entity_id,
                           old_values=old, new_values=new, reason=reason)


def _dup_error(matches: list[dict]) -> AppException:
    return conflict("POSSIBLE_DUPLICATE",
                    "Possible duplicate borrower. Send for Branch Manager review or confirm as a different person.",
                    "អាចជាអ្នកខ្ចីស្ទួន។ សូមបញ្ជូនទៅប្រធានសាខាពិនិត្យ ឬបញ្ជាក់ថាជាបុគ្គលផ្សេង។",
                    {"matches": matches})


def _audit_snapshot(b: Borrower) -> dict:
    """FR-AUD-004: never the identification number itself."""
    return {"customer_code": b.customer_code, "name_en": b.name_en, "name_km": b.name_km, "phone": b.phone,
            "phone_alt": b.phone_alt, "status": b.status, "id_type": b.id_type, "id_masked": crypto.mask(b.id_last4),
            "address": b.address, "registration_no": b.registration_no, "occupation": b.occupation}


async def _handle_duplicates(db, b: Borrower, action: Optional[str], reason: Optional[str], user: CurrentUser) -> None:
    matches = await find_duplicates(db, b)
    if not matches:
        if b.duplicate_review == "PENDING":
            b.duplicate_review, b.duplicate_matches = "NONE", []
        return
    if action is None:
        raise _dup_error(matches)
    if action == "CONFIRM_DISTINCT":
        # Only the Branch Manager (borrowers.approve) confirms; the record is never merged.
        if not user.has_permission("borrowers", "approve"):
            raise forbidden("Only a Branch Manager can confirm a suspected duplicate")
        if not reason:
            raise unprocessable("ERR_VALIDATION_FAILED", "A reason is required to confirm a suspected duplicate",
                                "តម្រូវឱ្យមានមូលហេតុ", [{"field": "duplicate_reason", "message": "Required"}])
        b.duplicate_review, b.duplicate_reviewed_by, b.duplicate_review_reason = "CONFIRMED", user.id, reason
    else:
        b.duplicate_review = "PENDING"
    b.duplicate_matches = matches


# ----------------------------------------------------------------------------- endpoints
@router.get("")
async def list_borrowers(
    q: Optional[str] = None,
    status: Optional[str] = None,
    borrower_type: Optional[str] = None,
    branch_id: Optional[uuid.UUID] = None,
    duplicate_review: Optional[str] = None,
    id_number: Optional[str] = Query(None, description="Exact identification number (restricted)"),
    sort: Optional[str] = None,
    page: int = 1,
    page_size: int = Query(25, le=100),
    current_user: CurrentUser = Depends(require_permission("borrowers", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-BOR-009: code, name (EN/KM partial), phone; identification exact and permission-restricted; within scope."""
    stmt = select(Borrower)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Borrower.branch_id == scope)
    elif branch_id:
        stmt = stmt.where(Borrower.branch_id == branch_id)
    if q:
        term = q.strip()
        like = f"%{term}%"
        conds = [Borrower.customer_code.ilike(like), Borrower.name_en.ilike(like), Borrower.name_km.ilike(like),
                 Borrower.trading_name.ilike(like)]
        digits = re.sub(r"\D", "", term)
        if len(digits) >= 6:
            if digits.startswith("855"):
                digits = "0" + digits[3:]
            conds += [Borrower.phone.like(f"%{digits}%"), Borrower.phone_alt.like(f"%{digits}%")]
        stmt = stmt.where(or_(*conds))
    if id_number:
        if not _can_see_full_id(current_user):
            raise forbidden("Searching by identification number is restricted")
        stmt = stmt.where(Borrower.id_number_hash == crypto.search_hash(id_number))
    if status:
        stmt = stmt.where(Borrower.status == status)
    if borrower_type:
        stmt = stmt.where(Borrower.borrower_type == borrower_type)
    if duplicate_review:
        stmt = stmt.where(Borrower.duplicate_review == duplicate_review)
    stmt = apply_sort(stmt, Borrower, sort, ("customer_code", "name_en", "created_at", "status"))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    branches = await _branches(db)
    return ok([_summary(b, branches) for b in rows], page=page, page_size=page_size, total=total)


@router.get("/stats")
async def borrower_stats(
    current_user: CurrentUser = Depends(require_permission("borrowers", "view")),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func

    stmt = select(Borrower.status, func.count()).group_by(Borrower.status)
    pend = select(func.count()).select_from(Borrower).where(Borrower.duplicate_review == "PENDING")
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Borrower.branch_id == scope)
        pend = pend.where(Borrower.branch_id == scope)
    counts = {s: n for s, n in (await db.execute(stmt)).all()}
    return ok({"by_status": counts, "total": sum(counts.values()), "pending_duplicates": (await db.execute(pend)).scalar() or 0})


@router.post("/check-duplicates")
async def check_duplicates(
    payload: BorrowerCreate,
    current_user: CurrentUser = Depends(require_permission("borrowers", "create")),
    db: AsyncSession = Depends(get_db),
):
    b = Borrower(borrower_type=payload.borrower_type)
    b.id = None  # type: ignore[assignment]
    _apply(b, payload)
    return ok({"matches": await find_duplicates(db, b)})


@router.post("", status_code=201)
async def create_borrower(
    payload: BorrowerCreate,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("borrowers", "create")),
    db: AsyncSession = Depends(get_db),
):
    scope = branch_scope(current_user)
    branch_id = payload.branch_id or current_user.branch_id
    if scope is not None and branch_id != scope:
        raise forbidden("You can register borrowers only in your own branch")
    if not branch_id or not (await db.execute(select(Branch).where(Branch.id == branch_id))).scalar_one_or_none():
        raise unprocessable("ERR_VALIDATION_FAILED", "Branch is required", "តម្រូវឱ្យមានសាខា",
                            [{"field": "branch_id", "message": "Required"}])

    b = Borrower(borrower_type=payload.borrower_type, branch_id=branch_id, status="PROSPECT",
                 preferred_lang=payload.preferred_lang or "km", created_by=current_user.id, address={})
    _apply(b, payload)
    contacts = []
    for c in payload.contacts:
        norm = crypto.normalise_id(c.id_number) if c.id_number else None
        contacts.append(BorrowerContact(kind=c.kind, name=c.name, relationship_=c.relationship, phone=c.phone,
                                        position=c.position, id_last4=norm[-4:] if norm else None,
                                        id_number_enc=crypto.encrypt(norm) if norm else None, created_by=current_user.id))
    errs = _mandatory_errors(b, contacts)
    if errs:
        raise unprocessable("ERR_VALIDATION_FAILED", "Mandatory borrower fields are missing", "ខ្វះព័ត៌មានចាំបាច់របស់អ្នកខ្ចី", errs)

    b.id = None  # type: ignore[assignment]
    await _handle_duplicates(db, b, payload.duplicate_action, payload.duplicate_reason, current_user)
    b.id = uuid.uuid4()

    s = await get_system_settings(db)
    prefix = (s.number_prefixes or {}).get("CUSTOMER", "C")
    b.customer_code = await next_document_number(db, "CUSTOMER", prefix=prefix, with_year=False, pad=5)
    b.contacts = contacts
    db.add(b)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", str(b.id), new=_audit_snapshot(b),
                 reason=payload.duplicate_reason if b.duplicate_review != "NONE" else None)
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.get("/{borrower_id}")
async def get_borrower(
    borrower_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_permission("borrowers", "view")),
    db: AsyncSession = Depends(get_db),
):
    return ok(await _detail(db, await _load(db, borrower_id, current_user), current_user))


@router.get("/{borrower_id}/identification")
async def reveal_identification(
    borrower_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("borrowers", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-BOR-013: full number only for permitted users; every view is logged (without the number)."""
    if not _can_see_full_id(current_user):
        raise forbidden("You are not permitted to view full identification numbers")
    b = await _load(db, borrower_id, current_user)
    if not b.id_number_enc:
        raise not_found("Identification")
    number = crypto.decrypt(b.id_number_enc)
    await _audit(db, request, current_user, "VIEW_SENSITIVE", str(b.id), new={"field": "id_number", "id_type": b.id_type})
    await db.commit()
    return ok({"id_type": b.id_type, "id_number": number})


@router.patch("/{borrower_id}")
async def update_borrower(
    borrower_id: uuid.UUID,
    payload: BorrowerUpdate,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("borrowers", "update")),
    db: AsyncSession = Depends(get_db),
):
    b = await _load(db, borrower_id, current_user)
    if b.row_version != payload.row_version:
        raise conflict("STALE_VERSION", "This borrower was changed by someone else. Reload and try again.",
                       "អ្នកខ្ចីនេះត្រូវបានកែប្រែដោយអ្នកផ្សេង។ សូមផ្ទុកឡើងវិញ។", {"current": b.row_version})
    if b.status == "DECEASED":
        raise conflict("BORROWER_CLOSED", "Deceased borrower records cannot be edited", "មិនអាចកែប្រែកំណត់ត្រាអ្នកខ្ចីដែលបានទទួលមរណភាព")
    # Alternative flow A2: name or identification changes need Branch Manager authority.
    sensitive = {"name_en", "name_km", "id_type", "id_number", "date_of_birth", "registration_no"} & payload.model_fields_set
    changed = [f for f in sensitive if f != "id_number" and getattr(payload, f) != getattr(b, f)]
    if "id_number" in sensitive and payload.id_number is not None and crypto.search_hash(payload.id_number) != b.id_number_hash:
        changed.append("id_number")
    if changed and not current_user.has_permission("borrowers", "approve"):
        raise AppException(403, "CHANGE_REQUIRES_APPROVAL",
                           f"Changing {', '.join(sorted(changed))} needs a Branch Manager",
                           "ការប្តូរឈ្មោះ ឬអត្តសញ្ញាណ តម្រូវឱ្យមានប្រធានសាខា", {"fields": sorted(changed)})
    old = _audit_snapshot(b)
    _apply(b, payload)
    errs = _mandatory_errors(b, list(b.contacts))
    if errs:
        raise unprocessable("ERR_VALIDATION_FAILED", "Mandatory borrower fields are missing", "ខ្វះព័ត៌មានចាំបាច់របស់អ្នកខ្ចី", errs)
    if {"phone", "phone_alt", "id_number", "name_en", "date_of_birth", "registration_no"} & payload.model_fields_set:
        if b.duplicate_review != "CONFIRMED" or changed:
            await _handle_duplicates(db, b, payload.duplicate_action, payload.duplicate_reason, current_user)
    b.row_version += 1
    await _audit(db, request, current_user, "UPDATE", str(b.id), old=old, new=_audit_snapshot(b))
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.post("/{borrower_id}/duplicate-review")
async def review_duplicate(
    borrower_id: uuid.UUID,
    payload: DuplicateDecision,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("borrowers", "approve")),
    db: AsyncSession = Depends(get_db),
):
    """AT-BOR-01: Branch Manager decides; matched records are never changed or merged."""
    b = await _load(db, borrower_id, current_user)
    if b.duplicate_review != "PENDING":
        raise conflict("INVALID_STATUS_TRANSITION", "No duplicate review is pending", "មិនមានការពិនិត្យស្ទួនកំពុងរង់ចាំទេ")
    if b.created_by == current_user.id:
        raise AppException(403, "SOD_VIOLATION", "You cannot review a duplicate you registered",
                           "អ្នកមិនអាចពិនិត្យកំណត់ត្រាស្ទួនដែលអ្នកបានចុះឈ្មោះបានទេ")
    b.duplicate_reviewed_by, b.duplicate_review_reason = current_user.id, payload.reason
    if payload.decision == "CONFIRM_DISTINCT":
        b.duplicate_review = "CONFIRMED"
    else:
        b.duplicate_review = "REJECTED"
        b.status, b.status_reason = "INACTIVE", f"Duplicate of {', '.join(m['customer_code'] for m in b.duplicate_matches)}"
    b.row_version += 1
    await _audit(db, request, current_user, "DUPLICATE_" + payload.decision, str(b.id),
                 new={"matches": [m["customer_code"] for m in b.duplicate_matches]}, reason=payload.reason)
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


async def open_obligations(db: AsyncSession, borrower_id: uuid.UUID) -> list[str]:
    """BR-BOR-003: open loans, applications or unapplied balances block deactivation.
    Loans and applications arrive in a later phase; until then nothing can be open."""
    return []


@router.post("/{borrower_id}/status")
async def change_status(
    borrower_id: uuid.UUID,
    payload: StatusChange,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("borrowers", "approve")),
    db: AsyncSession = Depends(get_db),
):
    """FR-BOR-010: Branch Manager changes status with a reason (blacklisting requires approval authority)."""
    b = await _load(db, borrower_id, current_user)
    assert_transition(BORROWER_TRANSITIONS, b.status, payload.status, "Borrower")
    if payload.status in ("INACTIVE", "BLACKLISTED"):
        blockers = await open_obligations(db, b.id)
        if blockers and payload.status == "INACTIVE":
            raise conflict("OPEN_OBLIGATIONS", "Borrower has open loans or applications", "អ្នកខ្ចីមានប្រាក់កម្ចី ឬពាក្យស្នើកំពុងបើក",
                           {"open": blockers})
    if payload.status == "ACTIVE":
        raise conflict("INVALID_STATUS_TRANSITION", "A borrower becomes Active when a loan is approved",
                       "អ្នកខ្ចីក្លាយជាសកម្ម នៅពេលប្រាក់កម្ចីត្រូវបានអនុម័ត")
    old = b.status
    b.status, b.status_reason = payload.status, payload.reason
    b.row_version += 1
    await _audit(db, request, current_user, "STATUS_" + payload.status, str(b.id), old={"status": old},
                 new={"status": payload.status}, reason=payload.reason)
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


# ---- sub-records (FR-BOR-005, FR-BOR-006, FR-BOR-012)
@router.post("/{borrower_id}/incomes", status_code=201)
async def add_income(borrower_id: uuid.UUID, payload: IncomeIn, request: Request,
                     current_user: CurrentUser = Depends(require_permission("borrowers", "update")),
                     db: AsyncSession = Depends(get_db)):
    b = await _load(db, borrower_id, current_user)
    b.incomes.append(BorrowerIncome(**payload.model_dump(), created_by=current_user.id))
    b.row_version += 1
    await _audit(db, request, current_user, "ADD_INCOME", str(b.id), new=payload.model_dump())
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.post("/{borrower_id}/liabilities", status_code=201)
async def add_liability(borrower_id: uuid.UUID, payload: LiabilityIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("borrowers", "update")),
                        db: AsyncSession = Depends(get_db)):
    b = await _load(db, borrower_id, current_user)
    b.liabilities.append(BorrowerLiability(**payload.model_dump(), created_by=current_user.id))
    b.row_version += 1
    await _audit(db, request, current_user, "ADD_LIABILITY", str(b.id), new=payload.model_dump())
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.post("/{borrower_id}/contacts", status_code=201)
async def add_contact(borrower_id: uuid.UUID, payload: ContactIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("borrowers", "update")),
                      db: AsyncSession = Depends(get_db)):
    b = await _load(db, borrower_id, current_user)
    norm = crypto.normalise_id(payload.id_number) if payload.id_number else None
    b.contacts.append(BorrowerContact(kind=payload.kind, name=payload.name, relationship_=payload.relationship,
                                      phone=payload.phone, position=payload.position, id_last4=norm[-4:] if norm else None,
                                      id_number_enc=crypto.encrypt(norm) if norm else None, created_by=current_user.id))
    b.row_version += 1
    await _audit(db, request, current_user, "ADD_CONTACT", str(b.id),
                 new={"kind": payload.kind, "name": payload.name, "relationship": payload.relationship})
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.delete("/{borrower_id}/{kind}/{item_id}")
async def remove_sub_record(borrower_id: uuid.UUID, kind: Literal["incomes", "liabilities", "contacts"], item_id: uuid.UUID,
                            request: Request,
                            current_user: CurrentUser = Depends(require_permission("borrowers", "update")),
                            db: AsyncSession = Depends(get_db)):
    b = await _load(db, borrower_id, current_user)
    coll = getattr(b, kind)
    item = next((x for x in coll if x.id == item_id), None)
    if not item:
        raise not_found("Record")
    if kind == "contacts" and b.borrower_type == "BUSINESS" and item.kind == "REPRESENTATIVE" \
            and sum(1 for c in b.contacts if c.kind == "REPRESENTATIVE") <= 1:
        raise unprocessable("ERR_VALIDATION_FAILED", "A business borrower needs at least one authorised representative",
                            "អ្នកខ្ចីជាអាជីវកម្មត្រូវមានអ្នកតំណាងយ៉ាងហោចណាស់ម្នាក់")
    coll.remove(item)
    b.row_version += 1
    await _audit(db, request, current_user, "REMOVE_" + kind.upper().rstrip("S"), str(b.id), old={"id": str(item_id)})
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.post("/{borrower_id}/notes", status_code=201)
async def add_note(borrower_id: uuid.UUID, payload: NoteIn, request: Request,
                   current_user: CurrentUser = Depends(require_permission("borrowers", "update")),
                   db: AsyncSession = Depends(get_db)):
    b = await _load(db, borrower_id, current_user)
    b.notes.append(BorrowerNote(kind=payload.kind, body=payload.body, status="OPEN" if payload.kind != "NOTE" else "N/A",
                                created_by=current_user.id))
    await _audit(db, request, current_user, "ADD_" + payload.kind, str(b.id), new={"kind": payload.kind})
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.post("/{borrower_id}/notes/{note_id}/resolve")
async def resolve_note(borrower_id: uuid.UUID, note_id: uuid.UUID, payload: ResolveIn, request: Request,
                       current_user: CurrentUser = Depends(require_permission("borrowers", "approve")),
                       db: AsyncSession = Depends(get_db)):
    b = await _load(db, borrower_id, current_user)
    n = next((x for x in b.notes if x.id == note_id), None)
    if not n:
        raise not_found("Complaint")
    if n.kind == "NOTE" or n.status != "OPEN":
        raise conflict("INVALID_STATUS_TRANSITION", "Only open complaints or disputes can be resolved", "អាចដោះស្រាយបានតែបណ្តឹងដែលកំពុងបើក")
    n.status, n.resolution, n.resolved_by, n.resolved_at = "RESOLVED", payload.resolution, current_user.id, datetime.now(timezone.utc)
    await _audit(db, request, current_user, "RESOLVE_" + n.kind, str(b.id), reason=payload.resolution)
    await db.commit()
    return ok(await _detail(db, await _load(db, b.id, current_user), current_user))


@router.get("/{borrower_id}/history")
async def borrower_history(
    borrower_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_permission("borrowers", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-BOR-011: change timeline, loans (with applications), repayments and credit assessments."""
    from app.models.ledger import Repayment
    from app.models.origination import CreditAssessment, Loan, LoanApplication
    b = await _load(db, borrower_id, current_user)
    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    logs = (await db.execute(select(AuditLog).where(AuditLog.entity_type == "Borrower", AuditLog.entity_id == str(b.id))
                             .order_by(AuditLog.seq.desc()).limit(200))).scalars().all()
    loan_rows = (await db.execute(select(Loan).where(Loan.borrower_id == b.id).order_by(Loan.created_at.desc()))).scalars().all()
    loans = [{"id": str(l.id), "account_no": l.account_no, "status": l.status, "principal": str(l.principal), "currency": l.currency,
              "term": l.term, "created_at": l.created_at.isoformat()} for l in loan_rows]
    acct_no = {l.id: l.account_no for l in loan_rows}
    rep_rows = (await db.execute(select(Repayment).where(Repayment.loan_id.in_(list(acct_no) or [uuid.UUID(int=0)]))
                                 .order_by(Repayment.value_date.desc(), Repayment.created_at.desc()).limit(200))).scalars().all()
    reps = [{"id": str(r.id), "receipt_no": r.receipt_no, "loan_id": str(r.loan_id), "account_no": acct_no.get(r.loan_id),
             "value_date": r.value_date.isoformat(), "amount": str(r.amount), "currency": r.currency, "method": r.method,
             "status": r.status} for r in rep_rows]
    ca_rows = (await db.execute(select(CreditAssessment, LoanApplication).join(LoanApplication, LoanApplication.id == CreditAssessment.application_id)
                                .where(LoanApplication.borrower_id == b.id).order_by(CreditAssessment.created_at.desc()))).all()
    assessments = [{"id": str(c.id), "application_id": str(a.id), "application": a.reference, "version_no": c.version_no, "status": c.status,
                    "risk_grade": c.risk_grade, "dsr_pct": str(c.dsr_pct) if c.dsr_pct is not None else None,
                    "created_at": c.created_at.isoformat()} for c, a in ca_rows]
    return ok({
        "timeline": [{"action": l.action, "by": names.get(l.user_id), "role_code": l.role_code, "reason": l.reason,
                      "at": l.created_at.isoformat()} for l in logs],
        "loans": loans, "repayments": reps, "assessments": assessments,
    })
