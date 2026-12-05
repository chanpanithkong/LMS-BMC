"""Idempotency-Key handling for financial commands (§15.1, FR-DISB-007, FR-PAY-008).

Usage inside a handler (before any change):
    stored = await idem_lookup(db, request, user, scope, body)
    if stored is not None: return stored
    ... do the work ...
    resp = ok(...); await idem_save(db, request, user, scope, body, resp); await db.commit(); return resp
"""
import hashlib
import json
from typing import Any, Optional

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import conflict, unprocessable
from app.models.ledger import IdempotencyRecord


def _key(request: Request) -> str:
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if not key or len(key) > 80:
        raise unprocessable("IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header (1-80 characters) with financial commands",
                            "សូមផ្ញើ Idempotency-Key ជាមួយប្រតិបត្តិការហិរញ្ញវត្ថុ")
    return key


def _hash(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


async def idem_lookup(db: AsyncSession, request: Request, user, scope: str, body: Any) -> Optional[dict]:
    key = _key(request)
    rec = (await db.execute(select(IdempotencyRecord).where(IdempotencyRecord.key == key, IdempotencyRecord.user_id == user.id,
                                                            IdempotencyRecord.scope == scope))).scalar_one_or_none()
    if rec is None:
        return None
    if rec.request_hash != _hash(body):
        raise conflict("IDEMPOTENCY_CONFLICT", "This Idempotency-Key was already used with a different request",
                       "Idempotency-Key នេះត្រូវបានប្រើជាមួយសំណើផ្សេងរួចហើយ")
    out = dict(rec.response)
    out["idempotent_replay"] = True
    return out


async def idem_save(db: AsyncSession, request: Request, user, scope: str, body: Any, response: dict) -> None:
    db.add(IdempotencyRecord(key=_key(request), user_id=user.id, scope=scope, request_hash=_hash(body),
                             response=json.loads(json.dumps(response, default=str)), created_by=user.id))
    await db.flush()
