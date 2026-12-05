from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any, Dict, Optional
import urllib.parse
import uuid
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

settings = get_settings()

# SEC-001: Argon2id (memory_cost=65536 KiB, time_cost=3, parallelism=4)
_ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def validate_password_strength(password: str) -> Optional[str]:
    """FR-008: Min 8 chars, >=1 upper, >=1 lower, >=1 digit, >=1 special."""
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if not any(c.isupper() for c in password):
        return "Password must contain at least one uppercase letter."
    if not any(c.islower() for c in password):
        return "Password must contain at least one lowercase letter."
    if not any(c.isdigit() for c in password):
        return "Password must contain at least one digit."
    if not any(not c.isalnum() for c in password):
        return "Password must contain at least one special character."
    return None


def create_access_token(
    subject: str,
    role_code: str,
    permissions: Dict[str, Any],
    branch_id: Optional[str] = None,
    expires_delta: Optional[timedelta] = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    payload = {
        "sub": subject,
        "role": role_code,
        "permissions": permissions,
        "branch_id": branch_id,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(subject: str, family_id: Optional[str] = None) -> tuple[str, str, datetime]:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    jti = str(uuid.uuid4())
    fam = family_id or str(uuid.uuid4())
    payload = {
        "sub": subject,
        "type": "refresh",
        "jti": jti,
        "family": fam,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, expire


def decode_token(token: str) -> Dict[str, Any]:
    return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])


def create_password_reset_token(subject: str) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=15)
    payload = {
        "sub": subject,
        "type": "reset",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def round_usd(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def generate_totp_code(secret: str, for_time: Optional[int] = None, step: int = 30) -> str:
    padded = secret.strip().upper()
    padded += "=" * ((8 - len(padded) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = (for_time if for_time is not None else int(time.time())) // step
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1000000:06d}"


def verify_totp_code(secret: str, code: str, skew: int = 1) -> bool:
    clean = code.strip().replace(" ", "")
    if not secret or not clean.isdigit() or len(clean) != 6:
        return False
    now = int(time.time())
    for delta in range(-skew, skew + 1):
        if hmac.compare_digest(generate_totp_code(secret, now + delta * 30), clean):
            return True
    return False


def build_totp_uri(username: str, secret: str, issuer: str = "LMS") -> str:
    label = urllib.parse.quote(f"{issuer}:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={urllib.parse.quote(issuer)}&digits=6&period=30"


def round_usd_display(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def to_khr(usd_amount: Decimal | float | int, rate: Decimal | float | int, step: int = 100) -> Decimal:
    """NFR-021 & BR-014: Convert USD to KHR rounded to nearest 100 Riel."""
    raw = Decimal(str(usd_amount)) * Decimal(str(rate))
    if step <= 1:
        return raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    step_dec = Decimal(str(step))
    rounded = (raw / step_dec).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step_dec
    return rounded.quantize(Decimal("0.01"))
