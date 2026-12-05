"""Field encryption, search hashes and masking for identification numbers (FR-BOR-004, BR-SEC-004).

Keys derive from FIELD_ENCRYPTION_KEY (falls back to JWT_SECRET_KEY in development). In production
set FIELD_ENCRYPTION_KEY separately and keep it in the secrets store; rotating it needs re-encryption.
"""
import base64
import hashlib
import hmac
import os
import re

from cryptography.fernet import Fernet

from app.core.config import get_settings


def _master() -> bytes:
    secret = os.environ.get("FIELD_ENCRYPTION_KEY") or get_settings().JWT_SECRET_KEY
    return hashlib.sha256(("lms-field-key:" + secret).encode()).digest()


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_master()))


def normalise_id(value: str) -> str:
    """Upper-case, no spaces or dashes, so '0123 4567-8' and '012345678' match."""
    return re.sub(r"[\s\-./]", "", (value or "")).upper()


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode("ascii")).decode("utf-8")


def search_hash(value: str) -> str:
    """Keyed hash for exact-match search without storing the number in clear."""
    return hmac.new(_master(), normalise_id(value).encode("utf-8"), hashlib.sha256).hexdigest()


def mask(value_last4: str | None) -> str | None:
    if not value_last4:
        return None
    return "•••• " + value_last4


def sign(payload: str) -> str:
    return hmac.new(_master(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
