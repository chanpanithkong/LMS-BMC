"""ORG module: branches, currencies, exchange rates, business-day calendars, feature modules (§6.2)."""
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, get_client_ip, get_current_user, require_permission
from app.core.exceptions import conflict, not_found, unprocessable
from app.models.auth import Branch
from app.models.org import Currency, ExchangeRate, Holiday, HolidayCalendar
from app.schemas.common import ok
from app.services.common import get_system_settings, record_audit_log

router = APIRouter(tags=["Company, Branch & Configuration"])

# FR-ORG-009: optional modules switched per company by the Business Owner.
FEATURE_MODULES: Dict[str, tuple[str, str]] = {
    "collateral": ("Collateral", "ទ្រព្យធានា"),
    "guarantors": ("Guarantors", "អ្នកធានា"),
    "pawn": ("Pawn-backed loans", "ប្រាក់កម្ចីបញ្ចាំ"),
    "accounting": ("Built-in accounting", "គណនេយ្យក្នុងប្រព័ន្ធ"),
    "credit_bureau": ("Credit bureau", "ការិយាល័យឥណទាន"),
    # Phase 9: off until the legal review confirms them (V-01, V-09)
    "capitalisation": ("Capitalisation of overdue interest in restructuring", "ការបូកការប្រាក់ហួសកាលកំណត់ចូលប្រាក់ដើម"),
    "refinancing": ("Refinancing (new loan pays off an existing loan)", "ការរៀបចំហិរញ្ញប្បទានឡើងវិញ"),
}


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=entity_id,
                           old_values=old, new_values=new, reason=reason)


# ----------------------------------------------------------------------------- branches (FR-ORG-002)
class BranchIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=20, pattern=r"^[A-Z0-9-]+$")
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    manager_name: Optional[str] = None
    cash_points: int = Field(1, ge=0, le=50)
    calendar_code: str = "KH-DEFAULT"


class BranchPatch(BaseModel):
    name_en: Optional[str] = Field(None, min_length=2, max_length=120)
    name_km: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    manager_name: Optional[str] = None
    cash_points: Optional[int] = Field(None, ge=0, le=50)
    calendar_code: Optional[str] = None
    is_active: Optional[bool] = None


def _branch(b: Branch) -> dict:
    return {"id": str(b.id), "code": b.code, "name_en": b.name_en, "name_km": b.name_km, "address": b.address,
            "phone": b.phone, "manager_name": b.manager_name, "cash_points": b.cash_points,
            "calendar_code": b.calendar_code, "is_active": b.is_active}


@router.get("/branches")
async def list_branches(
    include_inactive: bool = False,
    _: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Branch).order_by(Branch.code)
    if not include_inactive:
        stmt = stmt.where(Branch.is_active.is_(True))
    return ok([_branch(b) for b in (await db.execute(stmt)).scalars().all()])


@router.post("/branches", status_code=201)
async def create_branch(payload: BranchIn, request: Request,
                        current_user: CurrentUser = Depends(require_permission("settings", "update")),
                        db: AsyncSession = Depends(get_db)):
    if (await db.execute(select(Branch).where(Branch.code == payload.code))).scalar_one_or_none():
        raise conflict("ERR_DUPLICATE", f"Branch code {payload.code} already exists", f"លេខកូដសាខា {payload.code} មានរួចហើយ")
    b = Branch(**payload.model_dump())
    db.add(b)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "Branch", str(b.id), new=payload.model_dump())
    await db.commit()
    return ok(_branch(b))


@router.patch("/branches/{branch_id}")
async def update_branch(branch_id: uuid.UUID, payload: BranchPatch, request: Request,
                        current_user: CurrentUser = Depends(require_permission("settings", "update")),
                        db: AsyncSession = Depends(get_db)):
    b = (await db.execute(select(Branch).where(Branch.id == branch_id))).scalar_one_or_none()
    if not b:
        raise not_found("Branch")
    old = _branch(b)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(b, k, v)
    await _audit(db, request, current_user, "UPDATE", "Branch", str(b.id), old=old, new=payload.model_dump(exclude_unset=True))
    await db.commit()
    return ok(_branch(b))


# ----------------------------------------------------------------------------- currencies (FR-ORG-003)
@router.get("/currencies")
async def list_currencies(_: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Currency).order_by(Currency.code))).scalars().all()
    return ok([{"code": c.code, "name_en": c.name_en, "name_km": c.name_km, "symbol": c.symbol,
                "decimals": c.decimals, "is_active": c.is_active} for c in rows])


# ----------------------------------------------------------------------------- exchange rates (FR-ORG-004)
class RateIn(BaseModel):
    from_currency: str = Field("USD", pattern="^[A-Z]{3}$")
    to_currency: str = Field("KHR", pattern="^[A-Z]{3}$")
    rate: Decimal = Field(..., gt=0)
    effective_date: date
    source: str = Field(..., min_length=2, max_length=80)


def _rate(r: ExchangeRate, names: dict) -> dict:
    return {"id": str(r.id), "from_currency": r.from_currency, "to_currency": r.to_currency, "rate": str(r.rate),
            "effective_date": r.effective_date.isoformat(), "source": r.source,
            "created_by": names.get(r.created_by), "created_at": r.created_at.isoformat()}


async def rate_on(db: AsyncSession, on: date, from_ccy: str = "USD", to_ccy: str = "KHR") -> Optional[ExchangeRate]:
    """The rate in force on a date: latest effective_date not after it."""
    return (await db.execute(
        select(ExchangeRate).where(ExchangeRate.from_currency == from_ccy, ExchangeRate.to_currency == to_ccy,
                                   ExchangeRate.effective_date <= on)
        .order_by(ExchangeRate.effective_date.desc()).limit(1)
    )).scalar_one_or_none()


@router.get("/exchange-rates")
async def list_rates(_: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    from app.models.auth import User

    names = {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}
    rows = (await db.execute(select(ExchangeRate).order_by(ExchangeRate.effective_date.desc()).limit(200))).scalars().all()
    current = await rate_on(db, date.today())
    return ok({"current": _rate(current, names) if current else None, "history": [_rate(r, names) for r in rows]})


@router.post("/exchange-rates", status_code=201)
async def add_rate(payload: RateIn, request: Request,
                   current_user: CurrentUser = Depends(require_permission("settings", "update")),
                   db: AsyncSession = Depends(get_db)):
    if payload.from_currency == payload.to_currency:
        raise unprocessable("ERR_VALIDATION_FAILED", "Currencies must differ", "រូបិយប័ណ្ណត្រូវតែខុសគ្នា")
    exists = (await db.execute(select(ExchangeRate).where(
        ExchangeRate.from_currency == payload.from_currency, ExchangeRate.to_currency == payload.to_currency,
        ExchangeRate.effective_date == payload.effective_date))).scalar_one_or_none()
    if exists:
        raise conflict("RATE_EXISTS", "A rate for this date already exists; rates are not edited, enter the next date",
                       "មានអត្រាសម្រាប់ថ្ងៃនេះរួចហើយ")
    r = ExchangeRate(**payload.model_dump(), created_by=current_user.id)
    db.add(r)
    await db.flush()
    # Keep the header pill's rate in step with the rate in force today.
    cur = await rate_on(db, date.today())
    if cur is not None and payload.from_currency == "USD" and payload.to_currency == "KHR":
        s = await get_system_settings(db)
        s.exchange_rate_khr = cur.rate
    await _audit(db, request, current_user, "CREATE", "ExchangeRate", str(r.id), new=payload.model_dump())
    await db.commit()
    return ok(_rate(r, {current_user.id: current_user.username}))


# ----------------------------------------------------------------------------- calendars (FR-ORG-005)
class CalendarIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=30, pattern=r"^[A-Z0-9-]+$")
    name_en: str
    name_km: Optional[str] = None
    weekend_days: List[int] = Field(default_factory=lambda: [6, 7])


class HolidayIn(BaseModel):
    holiday_date: date
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = None
    notes: Optional[str] = None


class WeekendIn(BaseModel):
    weekend_days: List[int]


def _calendar(c: HolidayCalendar) -> dict:
    by_year: Dict[int, int] = {}
    for h in c.holidays:
        by_year[h.holiday_date.year] = by_year.get(h.holiday_date.year, 0) + 1
    return {"id": str(c.id), "code": c.code, "name_en": c.name_en, "name_km": c.name_km,
            "weekend_days": c.weekend_days, "confirmed_years": sorted(c.confirmed_years or []),
            "holiday_counts": {str(k): v for k, v in sorted(by_year.items())},
            "holidays": [{"id": str(h.id), "holiday_date": h.holiday_date.isoformat(), "name_en": h.name_en,
                          "name_km": h.name_km, "notes": h.notes}
                         for h in sorted(c.holidays, key=lambda x: x.holiday_date)]}


async def _load_cal(db: AsyncSession, cal_id: uuid.UUID) -> HolidayCalendar:
    c = (await db.execute(select(HolidayCalendar).options(selectinload(HolidayCalendar.holidays))
                          .where(HolidayCalendar.id == cal_id))).scalar_one_or_none()
    if not c:
        raise not_found("Holiday calendar")
    return c


@router.get("/holiday-calendars")
async def list_calendars(_: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(HolidayCalendar).options(selectinload(HolidayCalendar.holidays))
                             .order_by(HolidayCalendar.code))).scalars().all()
    return ok([_calendar(c) for c in rows])


@router.post("/holiday-calendars", status_code=201)
async def create_calendar(payload: CalendarIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("settings", "update")),
                          db: AsyncSession = Depends(get_db)):
    if any(d < 1 or d > 7 for d in payload.weekend_days):
        raise unprocessable("ERR_VALIDATION_FAILED", "Weekend days are 1 (Mon) to 7 (Sun)")
    if (await db.execute(select(HolidayCalendar).where(HolidayCalendar.code == payload.code))).scalar_one_or_none():
        raise conflict("ERR_DUPLICATE", "Calendar code already exists", "លេខកូដប្រតិទិនមានរួចហើយ")
    c = HolidayCalendar(**payload.model_dump(), confirmed_years=[])
    db.add(c)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "HolidayCalendar", str(c.id), new=payload.model_dump())
    await db.commit()
    return ok(_calendar(await _load_cal(db, c.id)))


@router.patch("/holiday-calendars/{cal_id}")
async def update_weekend(cal_id: uuid.UUID, payload: WeekendIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("settings", "update")),
                         db: AsyncSession = Depends(get_db)):
    c = await _load_cal(db, cal_id)
    if any(d < 1 or d > 7 for d in payload.weekend_days):
        raise unprocessable("ERR_VALIDATION_FAILED", "Weekend days are 1 (Mon) to 7 (Sun)")
    old = list(c.weekend_days)
    c.weekend_days = sorted(set(payload.weekend_days))
    await _audit(db, request, current_user, "UPDATE", "HolidayCalendar", str(c.id), old={"weekend_days": old},
                 new={"weekend_days": c.weekend_days})
    await db.commit()
    return ok(_calendar(await _load_cal(db, cal_id)))


@router.post("/holiday-calendars/{cal_id}/holidays", status_code=201)
async def add_holiday(cal_id: uuid.UUID, payload: HolidayIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("settings", "update")),
                      db: AsyncSession = Depends(get_db)):
    c = await _load_cal(db, cal_id)
    if any(h.holiday_date == payload.holiday_date for h in c.holidays):
        raise conflict("ERR_DUPLICATE", "That date is already a holiday", "ថ្ងៃនោះជាថ្ងៃឈប់សម្រាករួចហើយ")
    h = Holiday(calendar_id=c.id, **payload.model_dump())
    db.add(h)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "Holiday", str(h.id), new=payload.model_dump())
    await db.commit()
    return ok(_calendar(await _load_cal(db, cal_id)))


@router.delete("/holiday-calendars/{cal_id}/holidays/{holiday_id}")
async def remove_holiday(cal_id: uuid.UUID, holiday_id: uuid.UUID, request: Request,
                         current_user: CurrentUser = Depends(require_permission("settings", "update")),
                         db: AsyncSession = Depends(get_db)):
    c = await _load_cal(db, cal_id)
    h = next((x for x in c.holidays if x.id == holiday_id), None)
    if not h:
        raise not_found("Holiday")
    snap = {"holiday_date": h.holiday_date.isoformat(), "name_en": h.name_en}
    c.holidays.remove(h)
    await _audit(db, request, current_user, "DELETE", "Holiday", str(holiday_id), old=snap)
    await db.commit()
    return ok(_calendar(await _load_cal(db, cal_id)))


@router.post("/holiday-calendars/{cal_id}/confirm-year/{year}")
async def confirm_year(cal_id: uuid.UUID, year: int, request: Request,
                       current_user: CurrentUser = Depends(require_permission("settings", "update")),
                       db: AsyncSession = Depends(get_db)):
    """Marks a year's holiday list complete (from the official announcement); clears HOLIDAY_CALENDAR_MISSING."""
    c = await _load_cal(db, cal_id)
    if year < 2000 or year > 2100:
        raise unprocessable("ERR_VALIDATION_FAILED", "Year out of range")
    if year not in (c.confirmed_years or []):
        c.confirmed_years = sorted([*(c.confirmed_years or []), year])
    await _audit(db, request, current_user, "CONFIRM_YEAR", "HolidayCalendar", str(c.id), new={"year": year})
    await db.commit()
    return ok(_calendar(await _load_cal(db, cal_id)))


# ----------------------------------------------------------------------------- feature modules (FR-ORG-009)
class FeaturesIn(BaseModel):
    features: Dict[str, bool]


@router.get("/feature-modules")
async def get_features(_: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    s = await get_system_settings(db)
    enabled = (s.extra or {}).get("features", {})
    return ok([{"key": k, "name_en": v[0], "name_km": v[1], "enabled": bool(enabled.get(k, k in ("collateral", "guarantors")))}
               for k, v in FEATURE_MODULES.items()])


@router.put("/feature-modules")
async def set_features(payload: FeaturesIn, request: Request,
                       current_user: CurrentUser = Depends(require_permission("settings", "approve")),
                       db: AsyncSession = Depends(get_db)):
    unknown = [k for k in payload.features if k not in FEATURE_MODULES]
    if unknown:
        raise unprocessable("ERR_VALIDATION_FAILED", f"Unknown modules: {', '.join(unknown)}")
    s = await get_system_settings(db)
    extra = dict(s.extra or {})
    old = dict(extra.get("features", {}))
    extra["features"] = {**old, **payload.features}
    s.extra = extra
    await _audit(db, request, current_user, "UPDATE", "FeatureModules", str(s.id), old=old, new=extra["features"])
    await db.commit()
    return await get_features(current_user, db)
