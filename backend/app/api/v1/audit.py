"""AUD module: audit trail search/export, chain verification, login history (LMS-SRS-001 §6.22)."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.hardening import export_limit
from app.core.deps import CurrentUser, get_client_ip, require_permission
from app.models.auth import AuditLog, LoginHistory, User
from app.schemas.common import ok
from app.services.common import audit_hash, paginate, record_audit_log
from app.services.export_service import render_excel_workbook

router = APIRouter(tags=["Audit"])


def _filters(stmt, entity_type, entity_id, action, user_id, date_from, date_to, q):
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        stmt = stmt.where(AuditLog.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where((AuditLog.entity_type.ilike(like)) | (AuditLog.action.ilike(like)) | (AuditLog.endpoint.ilike(like))
                          | (AuditLog.entity_id.ilike(like)))
    return stmt


def _row(l: AuditLog, names: dict) -> dict:
    return {
        "id": str(l.id),
        "seq": l.seq,
        "user_id": str(l.user_id) if l.user_id else None,
        "username": names.get(l.user_id),
        "role_code": l.role_code,
        "client_ip": l.client_ip,
        "endpoint": l.endpoint,
        "action": l.action,
        "entity_type": l.entity_type,
        "entity_id": l.entity_id,
        "old_values": l.old_values,
        "new_values": l.new_values,
        "reason": l.reason,
        "entry_hash": l.entry_hash,
        "created_at": l.created_at.isoformat(),
    }


async def _usernames(db: AsyncSession) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


@router.get("/audit-logs")
async def list_audit_logs(
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    action: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = Query(25, le=100),
    current_user: CurrentUser = Depends(require_permission("audit", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUD-005: search by actor, entity, action and date."""
    stmt = _filters(select(AuditLog), entity_type, entity_id, action, user_id, date_from, date_to, q).order_by(AuditLog.seq.desc())
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    names = await _usernames(db)
    return ok([_row(r, names) for r in rows], page=page, page_size=page_size, total=total)


@router.get("/audit-logs/facets")
async def audit_facets(
    current_user: CurrentUser = Depends(require_permission("audit", "view")),
    db: AsyncSession = Depends(get_db),
):
    entity_types = (await db.execute(select(AuditLog.entity_type).distinct().order_by(AuditLog.entity_type))).scalars().all()
    actions = (await db.execute(select(AuditLog.action).distinct().order_by(AuditLog.action))).scalars().all()
    return ok({"entity_types": list(entity_types), "actions": list(actions)})


@router.get("/audit-logs/verify")
async def verify_chain(
    current_user: CurrentUser = Depends(require_permission("audit", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUD-003: recompute the hash chain; any edited or removed row breaks it."""
    rows = (await db.execute(select(AuditLog).order_by(AuditLog.seq.asc()))).scalars().all()
    prev = ""
    expected_seq = rows[0].seq if rows else 1
    for r in rows:
        if r.seq != expected_seq or r.prev_hash != prev or audit_hash(r) != r.entry_hash:
            return ok({"valid": False, "checked": len(rows), "broken_at_seq": r.seq})
        prev = r.entry_hash
        expected_seq += 1
    return ok({"valid": True, "checked": len(rows), "last_hash": prev})


@router.get("/audit-logs/export", dependencies=[Depends(export_limit)])
async def export_audit_logs(
    request: Request,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    action: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    q: Optional[str] = None,
    current_user: CurrentUser = Depends(require_permission("audit", "export")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUD-005: export is itself audited."""
    stmt = _filters(select(AuditLog), entity_type, entity_id, action, user_id, date_from, date_to, q).order_by(AuditLog.seq.desc()).limit(10000)
    rows = (await db.execute(stmt)).scalars().all()
    names = await _usernames(db)
    data = render_excel_workbook(
        sheet_title="Audit log",
        headers=["Seq", "Time (UTC)", "User", "Role", "Action", "Entity", "Entity ID", "Reason", "IP", "Endpoint", "Hash"],
        rows=[[r.seq, r.created_at.strftime("%d/%m/%Y %H:%M:%S"), names.get(r.user_id) or "", r.role_code or "", r.action,
               r.entity_type, r.entity_id or "", r.reason or "", r.client_ip or "", r.endpoint or "", r.entry_hash] for r in rows],
    )
    await record_audit_log(
        db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
        endpoint=str(request.url.path), action="EXPORT", entity_type="AuditLog", entity_id=None,
        new_values={"rows": len(rows), "filters": dict(request.query_params)},
    )
    await db.commit()
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="audit-log.xlsx"'})


@router.get("/login-history")
async def list_login_history(
    success: Optional[bool] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = Query(25, le=100),
    current_user: CurrentUser = Depends(require_permission("audit", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUTH-010: sign-in attempts with result, IP and device."""
    stmt = select(LoginHistory).order_by(LoginHistory.created_at.desc())
    if success is not None:
        stmt = stmt.where(LoginHistory.success.is_(success))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where((LoginHistory.username_attempted.ilike(like)) | (LoginHistory.ip_address.ilike(like)))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    return ok(
        [
            {
                "id": str(i.id),
                "username_attempted": i.username_attempted,
                "ip_address": i.ip_address,
                "user_agent": i.user_agent,
                "success": i.success,
                "failure_reason": i.failure_reason,
                "created_at": i.created_at.isoformat(),
            }
            for i in rows
        ],
        page=page, page_size=page_size, total=total,
    )


@router.get("/login-history/alerts")
async def failed_login_alerts(
    current_user: CurrentUser = Depends(require_permission("audit", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-AUTH-010: repeated failures across accounts from one IP in the last hour."""
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    stmt = (
        select(LoginHistory.ip_address, func.count().label("failures"),
               func.count(func.distinct(LoginHistory.username_attempted)).label("accounts"))
        .where(LoginHistory.success.is_(False), LoginHistory.created_at >= since)
        .group_by(LoginHistory.ip_address)
    )
    rows = (await db.execute(stmt)).all()
    alerts = [{"ip_address": r.ip_address, "failures": r.failures, "accounts": r.accounts}
              for r in rows if r.failures >= 5 and r.accounts >= 2]
    return ok(alerts)
