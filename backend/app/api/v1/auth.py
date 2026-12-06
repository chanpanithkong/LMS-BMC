from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, Optional
import uuid
from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, get_client_ip, get_current_user
from app.core.config import get_settings
from app.core.exceptions import AppException, forbidden, not_found, unauthorized, unprocessable
from app.core.security import (
    build_totp_uri,
    create_access_token,
    create_password_reset_token,
    create_refresh_token,
    decode_token,
    generate_totp_secret,
    hash_password,
    validate_password_strength,
    verify_password,
    verify_totp_code,
)
from app.models.auth import LoginHistory, RefreshToken, Role, User
from app.schemas.common import ok

router = APIRouter(prefix="/auth", tags=["Authentication"])

LOCKOUT_THRESHOLD = 5
LOCKOUT_WINDOW_MIN = 15


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _locked(until: datetime) -> AppException:
    return AppException(
        423, "ACCOUNT_LOCKED",
        "Account locked after repeated failed sign-ins. Try again later or ask an administrator to unlock it.",
        "គណនីត្រូវបានចាក់សោ ដោយសារការចូលខុសច្រើនដង។ សូមព្យាយាមម្តងទៀតនៅពេលក្រោយ ឬស្នើអ្នកគ្រប់គ្រងឱ្យដោះសោ។",
        {"locked_until": _aware(until).isoformat()},
    )

# Simple in-memory sliding window rate limiter for /auth/login (SEC-003: max 10 attempts/min per IP)
_login_attempts: Dict[str, list[float]] = {}


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=150)
    password: str = Field(..., min_length=1, max_length=128)
    totp_code: Optional[str] = None


class RefreshRequest(BaseModel):
    refresh_token: Optional[str] = None


class LanguagePrefRequest(BaseModel):
    preferred_lang: str = Field(..., pattern="^(en|km)$")


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


class PasswordResetRequest(BaseModel):
    username_or_email: str = Field(..., min_length=2, max_length=150)


class PasswordResetConfirmRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=8, max_length=128)


def _mfa_setup_required(user: User) -> bool:
    from app.core.hardening import mfa_setup_required
    return mfa_setup_required(user.role.code, bool(user.mfa_enabled))


def _serialize_user(user: User, perms: Dict[str, Dict[str, bool]]) -> Dict[str, Any]:
    return {
        "id": str(user.id),
        "username": user.username,
        "email": user.email,
        "full_name_en": user.full_name_en,
        "full_name_km": user.full_name_km,
        "phone": user.phone,
        "role_code": user.role.code,
        "role_name_en": user.role.name_en,
        "role_name_km": user.role.name_km,
        "branch_id": str(user.branch_id) if user.branch_id else None,
        "preferred_lang": user.preferred_lang,
        "mfa_enabled": user.mfa_enabled,
        "mfa_setup_required": _mfa_setup_required(user),
        "mfa_required": get_settings().mfa_enforced and user.role.code in get_settings().MFA_REQUIRED_ROLES,
        "permissions": perms,
    }


def _extract_perms(role: Role) -> Dict[str, Dict[str, bool]]:
    perms: Dict[str, Dict[str, bool]] = {}
    for p in role.permissions:
        perms[p.module] = {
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
    return perms


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    ip = get_client_ip(request)
    from app.core.hardening import hit_async  # NFR-SEC-007: login 10/min per IP (LOGIN_RATE_PER_MIN)
    await hit_async(f"login:{ip}", get_settings().LOGIN_RATE_PER_MIN, 60)

    stmt = (
        select(User)
        .options(selectinload(User.role).selectinload(Role.permissions))
        .where((User.username == payload.username) | (User.email == payload.username))
    )
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()
    ua = request.headers.get("User-Agent", "")
    now = datetime.now(timezone.utc)

    # FR-AUTH-010: 5 failed attempts within 15 minutes lock the account for 15 minutes.
    if user and user.locked_until and _aware(user.locked_until) > now:
        raise _locked(user.locked_until)

    if not user or not verify_password(payload.password, user.password_hash):
        db.add(
            LoginHistory(
                user_id=user.id if user else None,
                username_attempted=payload.username,
                ip_address=ip,
                user_agent=ua,
                success=False,
                failure_reason="Invalid username or password",
            )
        )
        if user:
            await db.flush()
            since = now - timedelta(minutes=LOCKOUT_WINDOW_MIN)
            failures = (await db.execute(
                select(func.count()).select_from(LoginHistory).where(
                    LoginHistory.user_id == user.id, LoginHistory.success.is_(False),
                    LoginHistory.created_at >= since,
                )
            )).scalar() or 0
            if failures >= LOCKOUT_THRESHOLD:
                user.locked_until = now + timedelta(minutes=LOCKOUT_WINDOW_MIN)
                await db.commit()
                raise _locked(user.locked_until)
        await db.commit()
        raise unauthorized("INVALID_CREDS", "Invalid username or password")

    if not user.is_active:
        db.add(
            LoginHistory(
                user_id=user.id,
                username_attempted=payload.username,
                ip_address=ip,
                user_agent=ua,
                success=False,
                failure_reason="Account deactivated",
            )
        )
        await db.commit()
        raise unauthorized("INVALID_CREDS", "Account is deactivated")

    if user.mfa_enabled:
        if not payload.totp_code:
            return ok({"mfa_required": True, "username": user.username})
        if not verify_totp_code(user.mfa_secret or "", payload.totp_code):
            db.add(
                LoginHistory(
                    user_id=user.id,
                    username_attempted=payload.username,
                    ip_address=ip,
                    user_agent=ua,
                    success=False,
                    failure_reason="Invalid MFA code",
                )
            )
            await db.commit()
            raise unauthorized("INVALID_MFA", "Invalid 6-digit authenticator code")

    perms = _extract_perms(user.role)
    access_token = create_access_token(
        subject=str(user.id),
        role_code=user.role.code,
        permissions=perms,
        branch_id=str(user.branch_id) if user.branch_id else None,
    )
    refresh_token, jti, expires_at = create_refresh_token(str(user.id))
    family_id = decode_token(refresh_token)["family"]

    db.add(RefreshToken(user_id=user.id, jti=jti, family_id=family_id, expires_at=expires_at))
    user.last_login_at = datetime.now(timezone.utc)
    user.locked_until = None
    db.add(
        LoginHistory(
            user_id=user.id,
            username_attempted=payload.username,
            ip_address=ip,
            user_agent=ua,
            success=True,
        )
    )
    await db.commit()

    _set_refresh_cookie(response, refresh_token)
    return ok(
        {
            "access_token": access_token,
            **({"refresh_token": refresh_token} if _token_in_body() else {}),
            "token_type": "bearer",
            "user": _serialize_user(user, perms),
            "permissions": perms,
        }
    )


def _cookie_path() -> str:
    return f"{get_settings().API_V1_PREFIX}/auth"


def _token_in_body() -> bool:
    """Phase 7: browsers keep the refresh token only in the HttpOnly cookie. Production never returns it in the body."""
    s = get_settings()
    return (not s.is_production) if s.REFRESH_TOKEN_IN_BODY is None else bool(s.REFRESH_TOKEN_IN_BODY)


def _set_refresh_cookie(response: Response, token: str) -> None:
    s = get_settings()
    secure = s.is_production if s.COOKIE_SECURE is None else bool(s.COOKIE_SECURE)
    response.set_cookie(key="refresh_token", value=token, httponly=True, samesite="strict", secure=secure,
                        max_age=7 * 24 * 3600, path=_cookie_path())


@router.post("/refresh")
async def refresh_access_token(
    response: Response,
    body: Optional[RefreshRequest] = None,
    refresh_token_cookie: Optional[str] = Cookie(default=None, alias="refresh_token"),
    db: AsyncSession = Depends(get_db),
):
    raw_token = refresh_token_cookie or (body.refresh_token if body else None)
    if not raw_token:
        raise unauthorized("ERR_TOKEN_EXPIRED", "Missing refresh token")
    try:
        payload = decode_token(raw_token)
    except Exception:
        raise unauthorized("ERR_TOKEN_EXPIRED", "Invalid or expired refresh token")

    if payload.get("type") != "refresh":
        raise unauthorized("ERR_TOKEN_EXPIRED", "Invalid token type")

    jti = payload.get("jti")
    res = await db.execute(select(RefreshToken).where(RefreshToken.jti == jti))
    stored = res.scalar_one_or_none()
    if not stored or stored.revoked:
        raise unauthorized("ERR_TOKEN_EXPIRED", "Refresh token revoked or unknown")

    stored.revoked = True
    user_stmt = (
        select(User)
        .options(selectinload(User.role).selectinload(Role.permissions))
        .where(User.id == stored.user_id)
    )
    ures = await db.execute(user_stmt)
    user = ures.scalar_one_or_none()
    if not user or not user.is_active:
        await db.commit()
        raise unauthorized("ERR_TOKEN_EXPIRED", "User inactive")

    perms = _extract_perms(user.role)
    new_access = create_access_token(
        subject=str(user.id),
        role_code=user.role.code,
        permissions=perms,
        branch_id=str(user.branch_id) if user.branch_id else None,
    )
    new_refresh, new_jti, new_exp = create_refresh_token(str(user.id), family_id=stored.family_id)
    db.add(RefreshToken(user_id=user.id, jti=new_jti, family_id=stored.family_id, expires_at=new_exp))
    await db.commit()

    _set_refresh_cookie(response, new_refresh)
    return ok({"access_token": new_access, **({"refresh_token": new_refresh} if _token_in_body() else {}), "token_type": "bearer"})


@router.post("/logout")
async def logout(
    response: Response,
    refresh_token_cookie: Optional[str] = Cookie(default=None, alias="refresh_token"),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if refresh_token_cookie:
        try:
            payload = decode_token(refresh_token_cookie)
            jti = payload.get("jti")
            res = await db.execute(select(RefreshToken).where(RefreshToken.jti == jti))
            rt = res.scalar_one_or_none()
            if rt:
                rt.revoked = True
                await db.commit()
        except Exception:
            pass
    response.delete_cookie("refresh_token", path=_cookie_path())
    response.delete_cookie("refresh_token")  # cookies set before phase 7 had the default path
    return ok({"logged_out": True})


@router.get("/me")
async def get_me(current_user: CurrentUser = Depends(get_current_user)):
    return ok(_serialize_user(current_user.user, current_user.permissions))


@router.patch("/me/language")
async def update_my_language(
    payload: LanguagePrefRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    current_user.user.preferred_lang = payload.preferred_lang
    await db.commit()
    return ok({"preferred_lang": current_user.user.preferred_lang})


@router.post("/change-password")
async def change_my_password(
    payload: ChangePasswordRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.user.password_hash):
        raise unauthorized("INVALID_CREDS", "Current password is incorrect")
    pwd_err = validate_password_strength(payload.new_password)
    if pwd_err:
        raise unprocessable("ERR_VALIDATION_FAILED", pwd_err)
    current_user.user.password_hash = hash_password(payload.new_password)
    await db.commit()
    return ok({"changed": True})


@router.get("/login-history")
async def list_my_login_history(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(LoginHistory)
            .where(LoginHistory.user_id == current_user.id)
            .order_by(LoginHistory.created_at.desc())
            .limit(30)
        )
    ).scalars().all()
    return ok(
        [
            {
                "id": str(r.id),
                "username_attempted": r.username_attempted,
                "ip_address": r.ip_address,
                "user_agent": r.user_agent,
                "success": r.success,
                "failure_reason": r.failure_reason,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    )


@router.post("/password-reset/request")
async def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    from app.core.hardening import hit_async
    await hit_async(f"reset:{get_client_ip(request)}", get_settings().RESET_RATE_PER_15MIN, 900)
    ident = payload.username_or_email.strip()
    user = (
        await db.execute(select(User).where((User.username == ident) | (User.email == ident), User.is_active == True))
    ).scalar_one_or_none()
    if not user:
        return ok({"sent": True, "message": "If an account exists, a reset token has been generated."})
    token = create_password_reset_token(str(user.id))
    if get_settings().is_production:  # never disclose the token in the response; it goes to the user's email
        from app.services.comms import send_reset_email
        await send_reset_email(db, user, token)
        return ok({"sent": True, "message": "If an account exists, a reset link has been sent to its email address."})
    return ok({"sent": True, "reset_token": token, "username": user.username})  # development and test only


@router.post("/password-reset/confirm")
async def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        decoded = decode_token(payload.token)
    except Exception:
        raise unauthorized("ERR_TOKEN_EXPIRED", "Invalid or expired reset token")
    if decoded.get("type") != "reset":
        raise unauthorized("ERR_TOKEN_EXPIRED", "Invalid reset token type")
    pwd_err = validate_password_strength(payload.new_password)
    if pwd_err:
        raise unprocessable("ERR_VALIDATION_FAILED", pwd_err)
    user = (await db.execute(select(User).where(User.id == uuid.UUID(decoded["sub"])))).scalar_one_or_none()
    if not user:
        raise unauthorized("INVALID_CREDS", "User not found")
    user.password_hash = hash_password(payload.new_password)
    await db.commit()
    return ok({"reset": True, "username": user.username})


class MfaCodeRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=12)


class MfaDisableRequest(BaseModel):
    password: str = Field(..., min_length=1)


@router.post("/mfa/setup")
async def setup_mfa(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    secret = generate_totp_secret()
    current_user.user.mfa_secret = secret
    await db.commit()
    return ok(
        {
            "secret": secret,
            "otpauth_uri": build_totp_uri(current_user.user.username, secret),
        }
    )


@router.post("/mfa/enable")
async def enable_mfa(
    payload: MfaCodeRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not current_user.user.mfa_secret or not verify_totp_code(current_user.user.mfa_secret, payload.code):
        raise unauthorized("INVALID_MFA", "Invalid 6-digit verification code")
    current_user.user.mfa_enabled = True
    await db.commit()
    return ok({"mfa_enabled": True})


@router.post("/mfa/disable")
async def disable_mfa(
    payload: MfaDisableRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(payload.password, current_user.user.password_hash):
        raise unauthorized("INVALID_CREDS", "Password is incorrect")
    from app.core.hardening import mfa_setup_required
    if mfa_setup_required(current_user.role_code, False):
        raise forbidden("Two-step sign-in is mandatory for your role and cannot be switched off")
    current_user.user.mfa_enabled = False
    current_user.user.mfa_secret = None
    await db.commit()
    return ok({"mfa_enabled": False})


@router.get("/sessions")
async def list_my_sessions(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    rows = (
        await db.execute(
            select(RefreshToken)
            .where(RefreshToken.user_id == current_user.id, RefreshToken.revoked == False, RefreshToken.expires_at > now)
            .order_by(RefreshToken.created_at.desc())
        )
    ).scalars().all()
    return ok(
        [
            {
                "id": str(r.id),
                "family_id": r.family_id[:12],
                "created_at": r.created_at.isoformat(),
                "expires_at": r.expires_at.isoformat(),
            }
            for r in rows
        ]
    )


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rt = (
        await db.execute(select(RefreshToken).where(RefreshToken.id == session_id, RefreshToken.user_id == current_user.id))
    ).scalar_one_or_none()
    if not rt:
        raise not_found("Session")
    rt.revoked = True
    await db.commit()
    return ok({"revoked": True, "id": str(rt.id)})
