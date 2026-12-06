"""Phase 6 hardening (NFR-SEC-005..007): rate limits, security headers, MFA enforcement for privileged roles.

RATE_LIMIT_BACKEND=memory (default) keeps sliding windows in process memory: with several API workers each worker counts
separately. RATE_LIMIT_BACKEND=database (phase 7) keeps fixed-window counters in the shared database table
rate_limit_counters, so the limit holds across workers and servers. Keep the reverse-proxy limits as the outer layer.
"""
import threading
import time
from typing import Callable, Optional

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings
from app.core.exceptions import AppException

_lock = threading.Lock()
_windows: dict[str, list[float]] = {}


def reset_rate_limits(prefix: str = "") -> None:
    with _lock:
        for k in [k for k in _windows if k.startswith(prefix)]:
            del _windows[k]


def hit(key: str, limit: int, window_s: int) -> None:
    """Sliding window; raises 429 RATE_LIMITED with Retry-After when the key is over its limit."""
    now = time.monotonic()
    with _lock:
        recent = [t for t in _windows.get(key, []) if now - t < window_s]
        if len(recent) >= limit:
            retry = int(window_s - (now - recent[0])) + 1
            _windows[key] = recent
            raise AppException(429, "RATE_LIMITED", f"Too many requests. Try again in {retry} seconds.",
                               f"សំណើច្រើនពេក សូមព្យាយាមម្តងទៀតក្នុងរយៈពេល {retry} វិនាទី", {"retry_after_seconds": retry})
        recent.append(now)
        _windows[key] = recent


async def hit_async(key: str, limit: int, window_s: int) -> None:
    """Dispatch to the configured backend. Database errors fall back to the in-memory window (never lock users out)."""
    if (get_settings().RATE_LIMIT_BACKEND or "memory").lower() != "database":
        return hit(key, limit, window_s)
    try:
        count, retry = await _db_hit(key, window_s)
    except AppException:
        raise
    except Exception:  # pragma: no cover - database unavailable
        return hit(key, limit, window_s)
    if count > limit:
        raise AppException(429, "RATE_LIMITED", f"Too many requests. Try again in {retry} seconds.",
                           f"សំណើច្រើនពេក សូមព្យាយាមម្តងទៀតក្នុងរយៈពេល {retry} វិនាទី", {"retry_after_seconds": retry})


async def _db_hit(key: str, window_s: int) -> tuple[int, int]:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select, update
    from sqlalchemy.exc import IntegrityError

    from app.core.database import AsyncSessionLocal
    from app.models.auth import RateLimitCounter

    now = time.time()
    bucket = int(now // window_s)
    retry = int(window_s - (now % window_s)) + 1
    k = f"{key}:{window_s}:{bucket}"[:200]
    async with AsyncSessionLocal() as db:
        res = await db.execute(update(RateLimitCounter).where(RateLimitCounter.key == k).values(count=RateLimitCounter.count + 1))
        if res.rowcount == 0:
            db.add(RateLimitCounter(key=k, count=1, expires_at=datetime.now(timezone.utc) + timedelta(seconds=retry + 1)))
            try:
                await db.commit()
                return 1, retry
            except IntegrityError:  # another worker created it first
                await db.rollback()
                await db.execute(update(RateLimitCounter).where(RateLimitCounter.key == k).values(count=RateLimitCounter.count + 1))
        await db.commit()
        count = (await db.execute(select(RateLimitCounter.count).where(RateLimitCounter.key == k))).scalar_one()
        return int(count), retry


async def purge_rate_limits(db) -> int:
    from datetime import datetime, timezone

    from sqlalchemy import delete

    from app.models.auth import RateLimitCounter
    res = await db.execute(delete(RateLimitCounter).where(RateLimitCounter.expires_at < datetime.now(timezone.utc)))
    await db.commit()
    return res.rowcount or 0


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown"))


def limit_by_ip(bucket: str, limit_attr: str, window_s: int) -> Callable:
    async def _dep(request: Request) -> None:
        await hit_async(f"{bucket}:{client_ip(request)}", int(getattr(get_settings(), limit_attr)), window_s)
    return _dep


def limit_by_user(bucket: str, limit_attr: str, window_s: int) -> Callable:
    """Use after authentication: keys on the bearer token subject (falls back to IP)."""
    async def _dep(request: Request) -> None:
        auth = request.headers.get("authorization", "")
        who = client_ip(request)
        if auth.lower().startswith("bearer "):
            try:
                from app.core.security import decode_token
                who = decode_token(auth[7:]).get("sub") or who
            except Exception:
                pass
        await hit_async(f"{bucket}:{who}", int(getattr(get_settings(), limit_attr)), window_s)
    return _dep


export_limit = limit_by_user("export", "EXPORT_RATE_PER_HOUR", 3600)
payment_limit = limit_by_user("payment", "PAYMENT_RATE_PER_MIN", 60)


# ----------------------------------------------------------------------------- security headers
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """OWASP secure headers. API responses are JSON or files, so the CSP denies everything except the API docs page."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        h.setdefault("Cross-Origin-Resource-Policy", "same-site")
        path = request.url.path
        if not (path.startswith("/docs") or path.endswith("openapi.json")):
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if path.startswith("/api/"):
            h.setdefault("Cache-Control", "no-store")
        if get_settings().is_production or request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


# ----------------------------------------------------------------------------- MFA for privileged roles
MFA_SETUP_PATHS = ("/auth/me", "/auth/mfa/setup", "/auth/mfa/enable", "/auth/logout", "/auth/refresh", "/auth/change-password",
                   "/auth/me/language")


def mfa_setup_required(role_code: str, mfa_enabled: bool) -> bool:
    s = get_settings()
    return s.mfa_enforced and role_code in s.MFA_REQUIRED_ROLES and not mfa_enabled


def check_mfa_gate(request: Optional[Request], role_code: str, mfa_enabled: bool) -> None:
    """NFR-SEC-001: a privileged user without MFA may only set it up; every other call returns 403 MFA_SETUP_REQUIRED."""
    if not mfa_setup_required(role_code, mfa_enabled):
        return
    path = request.url.path if request is not None else ""
    if any(path.endswith(p) for p in MFA_SETUP_PATHS):
        return
    raise AppException(403, "MFA_SETUP_REQUIRED", "Your role requires two-step sign-in. Set up an authenticator app on your account page first.",
                       "តួនាទីរបស់អ្នកតម្រូវឱ្យមានការចូលពីរជំហាន សូមកំណត់កម្មវិធីផ្ទៀងផ្ទាត់នៅទំព័រគណនីរបស់អ្នកជាមុនសិន")

