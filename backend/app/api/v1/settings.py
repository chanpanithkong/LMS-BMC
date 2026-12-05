from decimal import Decimal
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, get_client_ip, get_current_user, require_permission
from app.models.auth import Branch
from app.schemas.common import ok
from app.services.common import get_system_settings, record_audit_log

router = APIRouter(prefix="/settings", tags=["Settings & Administration"])


def _serialize(s) -> Dict[str, Any]:
    return {
        "id": str(s.id),
        "org_name_en": s.org_name_en,
        "org_name_km": s.org_name_km,
        "logo_url": s.logo_url,
        "address": s.address,
        "phone": s.phone,
        "email": s.email,
        "vat_tin": s.vat_tin,
        "default_lang": s.default_lang,
        "timezone": s.timezone,
        "primary_currency": s.primary_currency,
        "secondary_currency": s.secondary_currency,
        "exchange_rate_khr": float(s.exchange_rate_khr),
        "vat_rate_pct": float(s.vat_rate_pct),
        "khr_rounding_step": s.khr_rounding_step,
        "print_template_default": s.print_template_default,
        "number_prefixes": s.number_prefixes or {},
        "extra": s.extra or {},
    }


class SettingsUpdate(BaseModel):
    org_name_en: Optional[str] = Field(default=None, min_length=2, max_length=150)
    org_name_km: Optional[str] = None
    logo_url: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    vat_tin: Optional[str] = None
    default_lang: Optional[str] = Field(default=None, pattern="^(en|km)$")
    exchange_rate_khr: Optional[Decimal] = Field(default=None, gt=0)
    vat_rate_pct: Optional[Decimal] = Field(default=None, ge=0, le=100)
    khr_rounding_step: Optional[int] = Field(default=None, ge=1)
    print_template_default: Optional[str] = None
    number_prefixes: Optional[Dict[str, str]] = None
    extra: Optional[Dict[str, Any]] = None


@router.get("/public")
async def get_public_settings(db: AsyncSession = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    """Settings every signed-in user may read (names, currency, exchange rate)."""
    return ok(_serialize(await get_system_settings(db)))


@router.get("")
async def get_settings_full(
    current_user: CurrentUser = Depends(require_permission("settings", "view")),
    db: AsyncSession = Depends(get_db),
):
    return ok(_serialize(await get_system_settings(db)))


@router.patch("")
async def update_settings(
    payload: SettingsUpdate,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("settings", "update")),
    db: AsyncSession = Depends(get_db),
):
    s = await get_system_settings(db)
    old = _serialize(s)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    await record_audit_log(
        db,
        user_id=current_user.id,
        role_code=current_user.role_code,
        client_ip=get_client_ip(request),
        endpoint=str(request.url.path),
        action="UPDATE",
        entity_type="SystemSetting",
        entity_id=str(s.id),
        old_values=old,
        new_values=payload.model_dump(exclude_unset=True),
    )
    await db.commit()
    return ok(_serialize(s))


@router.get("/branches")
async def list_branches(db: AsyncSession = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    rows = (await db.execute(select(Branch).where(Branch.is_active == True).order_by(Branch.code))).scalars().all()  # noqa: E712
    return ok([{"id": str(b.id), "code": b.code, "name_en": b.name_en, "name_km": b.name_km} for b in rows])
