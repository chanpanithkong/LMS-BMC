"""Phase 7 backlog: jobs run by the background worker (app.main housekeeping loop).

- Scheduled end of day (§20.4): when EOD_SCHEDULE_ENABLED, closes yesterday before EOD_SCHEDULE_TIME and today after it,
  catching up any missed days, as the EOD_RUN_AS user. A failed run is retried after EOD_RETRY_MINUTES and the
  accountants are notified. Each business date still runs once (idempotent), exactly like the manual button.
- Document retention (FR-FIL-006): documents past their retention date and not on legal hold are listed for disposal;
  accountants/owners are notified once a day. Disposal itself is a deliberate, audited action (documents API).
"""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.config import get_settings
from app.models.auth import User
from app.models.ledger import EodRun

logger = logging.getLogger("app.worker")


def local_tz(name: str):
    """IANA zone; Cambodia has no daylight saving, so a fixed UTC+7 is a safe fallback without tzdata."""
    try:
        return ZoneInfo(name)
    except Exception:  # pragma: no cover
        return timezone(timedelta(hours=7), name)


def system_request(path: str) -> Request:
    """A synthetic request for services that record the endpoint and client IP in the audit log."""
    return Request({"type": "http", "method": "POST", "path": path, "raw_path": path.encode(), "query_string": b"",
                    "headers": [(b"user-agent", b"lms-scheduler")], "client": ("scheduler", 0), "server": ("localhost", 0),
                    "scheme": "http", "root_path": ""})


async def run_as(db: AsyncSession, username: str):
    from app.core.deps import CurrentUser
    from app.models.auth import Role
    u = (await db.execute(select(User).where(User.username == username, User.is_active.is_(True)))).scalar_one_or_none()
    if u is None:
        return None
    role = (await db.execute(select(Role).where(Role.id == u.role_id))).scalar_one_or_none()
    return CurrentUser(u, role.code if role else "SYSTEM", {})


def target_date(now_local: datetime, at: str) -> date:
    hh, mm = (int(x) for x in at.split(":"))
    passed = (now_local.hour, now_local.minute) >= (hh, mm)
    return now_local.date() if passed else now_local.date() - timedelta(days=1)


async def scheduled_eod(db: AsyncSession, now: Optional[datetime] = None) -> Optional[dict]:
    s = get_settings()
    if not s.EOD_SCHEDULE_ENABLED:
        return None
    from app.services import eod
    now_local = (now or datetime.now(timezone.utc)).astimezone(local_tz(s.TZ))
    target = target_date(now_local, s.EOD_SCHEDULE_TIME)
    last = await eod.last_completed(db)
    if last and last >= target:
        return None
    failed = (await db.execute(select(EodRun).where(EodRun.status == "FAILED").order_by(EodRun.updated_at.desc()))).scalars().first()
    if failed and failed.updated_at:
        upd = failed.updated_at if failed.updated_at.tzinfo else failed.updated_at.replace(tzinfo=timezone.utc)
        if (now or datetime.now(timezone.utc)) - upd < timedelta(minutes=s.EOD_RETRY_MINUTES):
            return {"status": "WAITING_RETRY", "business_date": target.isoformat()}
    user = await run_as(db, s.EOD_RUN_AS)
    if user is None:
        logger.warning("Scheduled end of day: user %s not found or inactive", s.EOD_RUN_AS)
        return {"status": "NO_USER"}
    from app.api.v1.notifications import notify
    try:
        runs = await eod.run_eod(db, system_request("/system/scheduled-eod"), user, target)
    except Exception as e:  # noqa: BLE001 - recorded on the EodRun and notified
        msg = str(getattr(e, "message", e))[:300]
        await notify(db, title=f"Scheduled end of day for {target.isoformat()} failed", message=msg, severity="ERROR",
                     href="/accounting?tab=eod", role_code="ACCT")
        await db.commit()
        return {"status": "FAILED", "business_date": target.isoformat(), "error": msg}
    balanced = all(((r.summary or {}).get("reconciliation") or {}).get("balanced", True) for r in runs)
    if not balanced:
        await notify(db, title=f"End of day {target.isoformat()}: reconciliation differences", severity="WARNING",
                     href="/accounting?tab=reconciliation", role_code="ACCT")
        await db.commit()
    return {"status": "COMPLETED", "dates": [r.business_date.isoformat() for r in runs], "balanced": balanced}


async def retention_notice(db: AsyncSession, today: Optional[date] = None) -> int:
    """Once a day: tell the Owner how many documents are due for retention disposal."""
    from app.api.v1.notifications import notify
    from app.models.auth import Notification
    from app.services.retention import due_documents
    today = today or date.today()
    title = f"Documents due for retention disposal ({today.isoformat()})"
    if (await db.execute(select(Notification).where(Notification.title.like(f"Documents due for retention disposal%{today.isoformat()}%")))).scalars().first():
        return 0
    n = len(await due_documents(db, today))
    if n:
        await notify(db, title=title, message=f"{n} document(s) are past their retention period and not on legal hold.",
                     severity="INFO", href="/documents?tab=retention", role_code="OWNER")
        await db.commit()
    return n


async def run_jobs(db: AsyncSession) -> dict:
    out = {}
    from app.core.hardening import purge_rate_limits
    for name, job in (("eod", scheduled_eod), ("retention", retention_notice), ("rate_limits", purge_rate_limits)):
        try:
            out[name] = await job(db)
        except Exception as e:  # pragma: no cover - one job never stops the others
            await db.rollback()
            logger.warning("Background job %s failed: %s", name, e)
            out[name] = {"error": str(e)}
    return out
