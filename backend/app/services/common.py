from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuditLog, DocumentSequence, SystemSetting


async def get_system_settings(db: AsyncSession) -> SystemSetting:
    res = await db.execute(select(SystemSetting).limit(1))
    setting = res.scalar_one_or_none()
    if setting is None:
        setting = SystemSetting()
        db.add(setting)
        await db.flush()
    return setting


async def next_document_number(
    db: AsyncSession,
    doc_type: str,
    prefix: Optional[str] = None,
    with_year: bool = True,
    pad: int = 5,
) -> str:
    """Generate sequential, gapless business document numbers e.g. WO-2026-00001 or CUST-00001."""
    year = datetime.now(timezone.utc).year
    seq_year = year if with_year else 0

    stmt = select(DocumentSequence).where(
        DocumentSequence.doc_type == doc_type,
        DocumentSequence.year == seq_year,
    )
    try:
        stmt_locked = stmt.with_for_update()
        res = await db.execute(stmt_locked)
    except Exception:
        res = await db.execute(stmt)

    seq = res.scalar_one_or_none()
    if seq is None:
        seq = DocumentSequence(doc_type=doc_type, year=seq_year, last_number=1)
        db.add(seq)
        await db.flush()
        num = 1
    else:
        seq.last_number += 1
        num = seq.last_number
        await db.flush()

    pfx = prefix or doc_type
    if with_year:
        return f"{pfx}-{year}-{num:0{pad}d}"
    return f"{pfx}-{num:0{pad}d}"


async def record_audit_log(
    db: AsyncSession,
    *,
    user_id: Optional[uuid.UUID],
    role_code: Optional[str],
    client_ip: Optional[str],
    endpoint: Optional[str],
    action: str,
    entity_type: str,
    entity_id: Optional[str],
    old_values: Optional[Dict[str, Any]] = None,
    new_values: Optional[Dict[str, Any]] = None,
    reason: Optional[str] = None,
) -> AuditLog:
    """FR-AUD-001..003: append-only audit trail, hash-chained so tampering is detectable."""
    last = (await db.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1))).scalar_one_or_none()
    seq = (last.seq + 1) if last else 1
    prev_hash = last.entry_hash if last else ""
    entry = AuditLog(
        seq=seq,
        prev_hash=prev_hash,
        user_id=user_id,
        role_code=role_code,
        client_ip=client_ip,
        endpoint=endpoint,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_values=_json_safe(old_values),
        new_values=_json_safe(new_values),
        reason=reason,
    )
    entry.entry_hash = audit_hash(entry)
    db.add(entry)
    await db.flush()
    return entry


def audit_hash(entry: AuditLog) -> str:
    """SHA-256 over the previous hash and this entry's content (BR-AUD-002)."""
    import hashlib
    import json

    body = json.dumps(
        [entry.seq, entry.prev_hash, str(entry.user_id or ""), entry.action, entry.entity_type, entry.entity_id or "",
         entry.old_values, entry.new_values, entry.reason or ""],
        sort_keys=True, ensure_ascii=False, default=str,
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _json_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_json_safe(v) for v in val]
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, (uuid.UUID, datetime, date)):
        return str(val)
    return val


# ----------------------------------------------------------------------------- list helpers
async def paginate(db: AsyncSession, stmt, page: int = 1, page_size: int = 25, max_page_size: int = 100):
    """Server-side pagination for list endpoints. Returns (rows, total, page, page_size).

    Usage in a router:
        rows, total, page, page_size = await paginate(db, stmt, page, page_size)
        return ok([serialize(r) for r in rows], page=page, page_size=page_size, total=total)
    """
    from sqlalchemy import func

    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 25), max_page_size))
    total = (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar() or 0
    rows = (await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return rows, int(total), page, page_size


def apply_sort(stmt, model, sort: Optional[str], allowed: tuple[str, ...], default: str = "-created_at"):
    """`sort` like "name_en" or "-created_at"; only columns in `allowed` are accepted."""
    key = (sort or default).strip()
    desc = key.startswith("-")
    col = key.lstrip("-")
    if col not in allowed:
        col, desc = default.lstrip("-"), default.startswith("-")
    column = getattr(model, col)
    return stmt.order_by(column.desc() if desc else column.asc())


# ----------------------------------------------------------------------------- state machines
def assert_transition(transitions: Dict[str, list[str]], current: str, target: str, entity: str = "Record") -> None:
    """Enforce an SRS 'Allowed transitions' table. Raises 409 INVALID_STATUS_TRANSITION otherwise.

    Example:
        PO_TRANSITIONS = {"DRAFT": ["PENDING_APPROVAL", "CANCELLED"], "PENDING_APPROVAL": ["APPROVED", "REJECTED"]}
        assert_transition(PO_TRANSITIONS, po.status, "APPROVED", "Purchase order")
    """
    from app.core.exceptions import conflict

    if target not in transitions.get(current, []):
        raise conflict(
            "INVALID_STATUS_TRANSITION",
            f"{entity} cannot move from {current} to {target}",
            f"{entity} មិនអាចប្តូរពី {current} ទៅ {target} បានទេ",
            {"current": current, "target": target, "allowed": transitions.get(current, [])},
        )


def assert_not_self_approval(created_by: Optional[uuid.UUID], approver_id: uuid.UUID) -> None:
    """Segregation of duties: the creator of a document may not approve it."""
    from app.core.exceptions import AppException

    if created_by is not None and created_by == approver_id:
        raise AppException(
            403, "SOD_VIOLATION",
            "You cannot approve a record you created (segregation of duties)",
            "អ្នកមិនអាចអនុម័តកំណត់ត្រាដែលអ្នកបានបង្កើតខ្លួនឯងបានទេ (ការបែងចែកភារកិច្ច)",
        )
