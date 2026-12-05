from datetime import date
from decimal import Decimal
from typing import Any, List, Optional
import uuid
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.core.security import hash_password, validate_password_strength
from app.core.rbac import FINANCIAL_ROLES
from app.models.auth import Branch, Role, RolePermission, User
from app.schemas.common import ok
from app.services.common import next_document_number, record_audit_log

router = APIRouter(tags=["Users & Access Control"])


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name_en: str = Field(..., min_length=2, max_length=120)
    full_name_km: Optional[str] = None
    phone: str = Field(..., pattern=r"^(\+855|0)[1-9][0-9]{7,8}$")
    role_id: uuid.UUID
    branch_id: Optional[uuid.UUID] = None
    preferred_lang: str = Field(default="en", pattern="^(en|km)$")
    department: Optional[str] = None
    job_title: Optional[str] = None
    hourly_cost_usd: Decimal = Field(default=Decimal("0.00"), ge=0)
    specializations: List[str] = Field(default_factory=list)
    approval_limit_usd: Decimal = Field(default=Decimal("0"), ge=0)
    approval_limit_khr: Decimal = Field(default=Decimal("0"), ge=0)


class UserUpdateRequest(BaseModel):
    full_name_en: Optional[str] = None
    full_name_km: Optional[str] = None
    phone: Optional[str] = Field(default=None, pattern=r"^(\+855|0)[1-9][0-9]{7,8}$")
    role_id: Optional[uuid.UUID] = None
    branch_id: Optional[uuid.UUID] = None
    is_active: Optional[bool] = None
    department: Optional[str] = None
    job_title: Optional[str] = None
    hourly_cost_usd: Optional[Decimal] = Field(default=None, ge=0)
    specializations: Optional[List[str]] = None
    reset_password: Optional[str] = None
    approval_limit_usd: Optional[Decimal] = Field(default=None, ge=0)
    approval_limit_khr: Optional[Decimal] = Field(default=None, ge=0)


class GrantDecision(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


def _sod(message: str, message_km: str) -> AppException:
    return AppException(403, "SOD_VIOLATION", message, message_km)


async def _apply_role_change(db: AsyncSession, user: User, role: Role, current_user: CurrentUser) -> str:
    """FR-AUTH-007 / BR-SEC-002. Returns 'APPLIED' or 'PENDING_OWNER_APPROVAL'.

    - Nobody changes their own role (TC-AUTH-003: an administrator cannot grant themself Cashier).
    - Financial roles take effect only after a Business Owner approves; an Owner may grant directly.
    """
    if user.id == current_user.id:
        raise _sod("You cannot change your own role", "អ្នកមិនអាចប្តូរតួនាទីរបស់ខ្លួនឯងបានទេ")
    if role.code in FINANCIAL_ROLES and current_user.role_code != "OWNER":
        user.pending_role_id = role.id
        user.pending_role_requested_by = current_user.id
        return "PENDING_OWNER_APPROVAL"
    user.role_id = role.id
    user.pending_role_id = None
    user.pending_role_requested_by = None
    return "APPLIED"


def _serialize(u: User, branches: dict) -> dict[str, Any]:
    from datetime import datetime, timezone

    locked = bool(u.locked_until and (u.locked_until if u.locked_until.tzinfo else u.locked_until.replace(tzinfo=timezone.utc)) > datetime.now(timezone.utc))
    b = branches.get(u.branch_id)
    return {
        "id": str(u.id),
        "username": u.username,
        "email": u.email,
        "full_name_en": u.full_name_en,
        "full_name_km": u.full_name_km,
        "phone": u.phone,
        "role_id": str(u.role_id),
        "role_code": u.role.code if u.role else "",
        "role_name_en": u.role.name_en if u.role else "",
        "role_name_km": u.role.name_km if u.role else "",
        "pending_role_id": str(u.pending_role_id) if u.pending_role_id else None,
        "pending_role_code": u.pending_role.code if u.pending_role else None,
        "pending_role_name_en": u.pending_role.name_en if u.pending_role else None,
        "pending_role_requested_by": str(u.pending_role_requested_by) if u.pending_role_requested_by else None,
        "branch_id": str(u.branch_id) if u.branch_id else None,
        "branch_code": b.code if b else None,
        "branch_name_en": b.name_en if b else None,
        "preferred_lang": u.preferred_lang,
        "is_active": u.is_active,
        "is_locked": locked,
        "mfa_enabled": u.mfa_enabled,
        "employee_code": u.employee_code,
        "department": u.department,
        "job_title": u.job_title,
        "approval_limit_usd": str(u.approval_limit_usd),
        "approval_limit_khr": str(u.approval_limit_khr),
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
    }


class PermissionItem(BaseModel):
    module: str
    can_view: bool = False
    can_create: bool = False
    can_update: bool = False
    can_delete: bool = False
    can_approve: bool = False
    can_reject: bool = False
    can_process: bool = False
    can_reverse: bool = False
    can_cancel: bool = False
    can_export: bool = False
    can_manage: bool = False


class RolePermissionsUpdateRequest(BaseModel):
    permissions: List[PermissionItem]


@router.get("/users")
async def list_users(
    q: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("users", "view")),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(User).options(selectinload(User.role), selectinload(User.pending_role)).order_by(User.created_at.desc())
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where((User.username.ilike(like)) | (User.full_name_en.ilike(like)) | (User.email.ilike(like)))
    users = (await db.execute(stmt)).scalars().all()
    branches = {b.id: b for b in (await db.execute(select(Branch))).scalars().all()}
    data = [_serialize(u, branches) for u in users]
    return ok(data, total=len(data))


@router.post("/users", status_code=201)
async def create_user(
    payload: UserCreateRequest,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("users", "create")),
    db: AsyncSession = Depends(get_db),
):
    pwd_err = validate_password_strength(payload.password)
    if pwd_err:
        raise unprocessable("ERR_VALIDATION_FAILED", pwd_err)

    existing = await db.execute(select(User).where((User.username == payload.username) | (User.email == payload.email)))
    if existing.scalar_one_or_none():
        raise conflict("ERR_DUPLICATE", "Username or email already exists")

    role_res = await db.execute(select(Role).where(Role.id == payload.role_id))
    role = role_res.scalar_one_or_none()
    if not role:
        raise not_found("Role")

    if payload.approval_limit_usd or payload.approval_limit_khr:
        if not current_user.has_permission("users", "approve"):
            raise AppException(403, "ERR_PERMISSION_DENIED", "Only the Business Owner sets approval limits",
                               "មានតែម្ចាស់អាជីវកម្មប៉ុណ្ណោះដែលកំណត់ដែនកំណត់អនុម័ត")
    pending_role = None
    effective_role = role
    if role.code in FINANCIAL_ROLES and current_user.role_code != "OWNER":
        pending_role = role
        effective_role = (await db.execute(select(Role).where(Role.code == "READONLY"))).scalar_one()

    emp_code = await next_document_number(db, "EMP", with_year=False, pad=3)
    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name_en=payload.full_name_en,
        full_name_km=payload.full_name_km,
        phone=payload.phone,
        role_id=effective_role.id,
        pending_role_id=pending_role.id if pending_role else None,
        pending_role_requested_by=current_user.id if pending_role else None,
        approval_limit_usd=payload.approval_limit_usd,
        approval_limit_khr=payload.approval_limit_khr,
        branch_id=payload.branch_id,
        preferred_lang=payload.preferred_lang,
        employee_code=emp_code,
        department=payload.department,
        job_title=payload.job_title,
        hourly_cost_usd=payload.hourly_cost_usd,
        specializations=payload.specializations,
        hire_date=date.today(),
        created_by=current_user.id,
    )
    db.add(user)
    await db.flush()
    await record_audit_log(
        db,
        user_id=current_user.id,
        role_code=current_user.role_code,
        client_ip=get_client_ip(request),
        endpoint=str(request.url.path),
        action="CREATE",
        entity_type="User",
        entity_id=str(user.id),
        new_values={"username": user.username, "role_code": effective_role.code,
                    "pending_role_code": pending_role.code if pending_role else None},
    )
    await db.commit()
    return ok({"id": str(user.id), "username": user.username, "employee_code": user.employee_code,
               "role_status": "PENDING_OWNER_APPROVAL" if pending_role else "APPLIED"})


@router.patch("/users/{user_id}")
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("users", "update")),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if not user:
        raise not_found("User")

    old_snap = {"is_active": user.is_active, "role_id": str(user.role_id), "branch_id": str(user.branch_id),
                "full_name_en": user.full_name_en, "approval_limit_usd": str(user.approval_limit_usd),
                "approval_limit_khr": str(user.approval_limit_khr)}
    if payload.reset_password:
        pwd_err = validate_password_strength(payload.reset_password)
        if pwd_err:
            raise unprocessable("ERR_VALIDATION_FAILED", pwd_err)
        user.password_hash = hash_password(payload.reset_password)

    if payload.is_active is False and user.id == current_user.id:
        raise _sod("You cannot deactivate your own account", "អ្នកមិនអាចបិទគណនីរបស់ខ្លួនឯងបានទេ")

    if payload.approval_limit_usd is not None or payload.approval_limit_khr is not None:
        # FR-AUTH-006: approval limits are an Owner decision.
        if not current_user.has_permission("users", "approve"):
            raise AppException(403, "ERR_PERMISSION_DENIED", "Only the Business Owner sets approval limits",
                               "មានតែម្ចាស់អាជីវកម្មប៉ុណ្ណោះដែលកំណត់ដែនកំណត់អនុម័ត")
        if user.id == current_user.id:
            raise _sod("You cannot change your own approval limits", "អ្នកមិនអាចប្តូរដែនកំណត់អនុម័តរបស់ខ្លួនឯងបានទេ")

    role_status = None
    if payload.role_id is not None and payload.role_id != user.role_id:
        role = (await db.execute(select(Role).where(Role.id == payload.role_id))).scalar_one_or_none()
        if not role:
            raise not_found("Role")
        role_status = await _apply_role_change(db, user, role, current_user)

    for field in ["full_name_en", "full_name_km", "phone", "branch_id", "is_active", "department", "job_title",
                  "approval_limit_usd", "approval_limit_khr"]:
        val = getattr(payload, field)
        if val is not None:
            setattr(user, field, val)

    await record_audit_log(
        db,
        user_id=current_user.id,
        role_code=current_user.role_code,
        client_ip=get_client_ip(request),
        endpoint=str(request.url.path),
        action="UPDATE" if not payload.reset_password else "UPDATE_RESET_PASSWORD",
        entity_type="User",
        entity_id=str(user.id),
        old_values=old_snap,
        new_values={"is_active": user.is_active, "role_id": str(user.role_id), "branch_id": str(user.branch_id),
                    "pending_role_id": str(user.pending_role_id) if user.pending_role_id else None,
                    "full_name_en": user.full_name_en, "approval_limit_usd": str(user.approval_limit_usd),
                    "approval_limit_khr": str(user.approval_limit_khr)},
    )
    await db.commit()
    return ok({"id": str(user.id), "updated": True, "role_status": role_status})


async def _load_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = (await db.execute(select(User).options(selectinload(User.role), selectinload(User.pending_role))
                             .where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise not_found("User")
    return user


@router.post("/users/{user_id}/approve-role")
async def approve_role_grant(
    user_id: uuid.UUID,
    payload: GrantDecision,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("users", "approve")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUTH-007: the Business Owner approves a pending financial role. Requester and grantee cannot approve."""
    user = await _load_user(db, user_id)
    if not user.pending_role_id:
        raise conflict("NO_PENDING_GRANT", "This user has no pending role grant", "អ្នកប្រើនេះមិនមានការស្នើតួនាទីកំពុងរង់ចាំទេ")
    if current_user.id in (user.pending_role_requested_by, user.id):
        raise _sod("The requester or grantee cannot approve this role grant",
                   "អ្នកស្នើ ឬអ្នកទទួលតួនាទី មិនអាចអនុម័តការផ្តល់តួនាទីនេះបានទេ")
    old_role = user.role.code
    new_role = user.pending_role.code
    user.role_id = user.pending_role_id
    user.pending_role_id = None
    user.pending_role_requested_by = None
    await record_audit_log(
        db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
        endpoint=str(request.url.path), action="APPROVE_ROLE_GRANT", entity_type="User", entity_id=str(user.id),
        old_values={"role_code": old_role}, new_values={"role_code": new_role}, reason=payload.reason,
    )
    await db.commit()
    return ok({"id": str(user.id), "role_code": new_role})


@router.post("/users/{user_id}/reject-role")
async def reject_role_grant(
    user_id: uuid.UUID,
    payload: GrantDecision,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("users", "approve")),
    db: AsyncSession = Depends(get_db),
):
    user = await _load_user(db, user_id)
    if not user.pending_role_id:
        raise conflict("NO_PENDING_GRANT", "This user has no pending role grant", "អ្នកប្រើនេះមិនមានការស្នើតួនាទីកំពុងរង់ចាំទេ")
    rejected = user.pending_role.code
    user.pending_role_id = None
    user.pending_role_requested_by = None
    await record_audit_log(
        db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
        endpoint=str(request.url.path), action="REJECT_ROLE_GRANT", entity_type="User", entity_id=str(user.id),
        old_values={"pending_role_code": rejected}, reason=payload.reason,
    )
    await db.commit()
    return ok({"id": str(user.id), "rejected_role_code": rejected})


@router.post("/users/{user_id}/unlock")
async def unlock_user(
    user_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("users", "update")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUTH-010: an administrator clears a lockout."""
    user = await _load_user(db, user_id)
    user.locked_until = None
    await record_audit_log(
        db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
        endpoint=str(request.url.path), action="UNLOCK", entity_type="User", entity_id=str(user.id),
    )
    await db.commit()
    return ok({"id": str(user.id), "is_locked": False})


@router.get("/roles")
async def list_roles(
    current_user: CurrentUser = Depends(require_permission("roles", "view")),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Role).options(selectinload(Role.permissions)).order_by(Role.code))
    roles = res.scalars().all()
    return ok(
        [
            {
                "id": str(r.id),
                "code": r.code,
                "name_en": r.name_en,
                "name_km": r.name_km,
                "description": r.description,
                "permissions": [
                    {
                        "module": p.module,
                        "can_view": p.can_view,
                        "can_create": p.can_create,
                        "can_update": p.can_update,
                        "can_delete": p.can_delete,
                        "can_approve": p.can_approve,
                        "can_reject": p.can_reject,
                        "can_process": p.can_process,
                        "can_reverse": p.can_reverse,
                        "can_cancel": p.can_cancel,
                        "can_export": p.can_export,
                        "can_manage": p.can_manage,
                    }
                    for p in r.permissions
                ],
            }
            for r in roles
        ]
    )


@router.patch("/roles/{role_id}/permissions")
async def update_role_permissions(
    role_id: uuid.UUID,
    payload: RolePermissionsUpdateRequest,
    request: Request,
    current_user: CurrentUser = Depends(require_permission("roles", "update")),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Role).options(selectinload(Role.permissions)).where(Role.id == role_id))
    role = res.scalar_one_or_none()
    if not role:
        raise not_found("Role")
    # BR-SEC-002: permissions of financial roles change only with Business Owner authority.
    if role.code in FINANCIAL_ROLES and not current_user.has_permission("roles", "approve"):
        raise AppException(403, "ERR_PERMISSION_DENIED",
                           "Changing a financial role's permissions requires the Business Owner",
                           "ការប្តូរសិទ្ធិតួនាទីហិរញ្ញវត្ថុ តម្រូវឱ្យមានម្ចាស់អាជីវកម្ម")
    if role.code == current_user.role_code and current_user.role_code != "SUPER_ADMIN":
        raise _sod("You cannot change the permissions of your own role", "អ្នកមិនអាចប្តូរសិទ្ធិនៃតួនាទីរបស់ខ្លួនឯងបានទេ")

    existing_map = {p.module: p for p in role.permissions}
    for item in payload.permissions:
        if item.module in existing_map:
            p = existing_map[item.module]
            for flag, val in item.model_dump(exclude={"module"}).items():
                setattr(p, flag, val)
        else:
            db.add(RolePermission(role_id=role.id, **item.model_dump()))

    await record_audit_log(
        db,
        user_id=current_user.id,
        role_code=current_user.role_code,
        client_ip=get_client_ip(request),
        endpoint=str(request.url.path),
        action="UPDATE",
        entity_type="RolePermissions",
        entity_id=str(role.id),
        new_values={"role_code": role.code, "modules_updated": len(payload.permissions)},
    )
    await db.commit()
    return ok({"role_id": str(role.id), "updated": True})
