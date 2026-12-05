from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.models.auth import AuditLog, User
from app.schemas.common import ok

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary")
async def dashboard_summary(
    current_user: CurrentUser = Depends(require_permission("dashboard", "view")),
    db: AsyncSession = Depends(get_db),
):
    """Role-scoped KPI cards. Replace/extend `kpis` with the SRS Dashboard module KPIs (M01)."""
    users_active = (await db.execute(select(func.count(User.id)).where(User.is_active == True))).scalar() or 0  # noqa: E712
    recent = (await db.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(10))).scalars().all()
    kpis = [
        {"key": "active_users", "label": "Active Users", "value": int(users_active), "format": "number"},
        # __DASHBOARD_KPIS__
    ]
    return ok(
        {
            "kpis": kpis,
            "series": [],  # e.g. [{"label": "Jan", "revenue": 1200.5}] for a trend chart
            "recent_activity": [
                {"action": a.action, "entity_type": a.entity_type, "entity_id": a.entity_id, "created_at": a.created_at.isoformat()}
                for a in recent
            ],
        }
    )
