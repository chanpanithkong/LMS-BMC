from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, require_permission
from app.models.auth import AuditLog, User
from app.schemas.common import ok

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary")
async def dashboard_summary(
    currency: str = "USD",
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
    portfolio = None
    if current_user.role_code not in ("SYSADMIN",):  # FR-DSH-001/005: portfolio metrics, same formulas as the reports
        from app.services.reports import dashboard_metrics
        portfolio = await dashboard_metrics(db, branch_scope(current_user), currency.upper())
        cur = portfolio["currency"]
        kpis = [
            {"key": "active_loans", "label": "Active loans", "value": portfolio["active_loans"], "format": "number"},
            {"key": "principal_outstanding", "label": "Principal outstanding", "value": portfolio["principal_outstanding"], "format": "money", "currency": cur},
            {"key": "par30", "label": "PAR30", "value": portfolio["par30"]["par_pct"], "format": "percent", "href": "/reports?code=RPT-17"},
            {"key": "overdue_balance", "label": "Overdue balance", "value": portfolio["overdue_balance"], "format": "money", "currency": cur,
             "href": "/collections"},
            {"key": "delinquent_loans", "label": "Delinquent loans", "value": portfolio["delinquent_loans"], "format": "number", "href": "/collections"},
            {"key": "period_disbursed", "label": "Disbursed this month", "value": portfolio["period_disbursed"], "format": "money", "currency": cur},
            {"key": "period_collected", "label": "Collected this month", "value": portfolio["period_collected"], "format": "money", "currency": cur},
            {"key": "collection_rate", "label": "Collection rate (month)", "value": portfolio["collection_rate_pct"], "format": "percent"},
            {"key": "pending_applications", "label": "Applications in progress", "value": portfolio["pending_applications"], "format": "number",
             "href": "/applications"},
            {"key": "awaiting_approval", "label": "Awaiting approval", "value": portfolio["awaiting_approval"], "format": "number", "href": "/approvals"},
            {"key": "upcoming_repayments", "label": "Installments due in 7 days", "value": portfolio["upcoming_repayments_7d"], "format": "number"},
            {"key": "cumulative_disbursed", "label": "Cumulative disbursed", "value": portfolio["cumulative_disbursed"], "format": "money", "currency": cur},
        ]
        if current_user.role_code == "COLLOFF":
            from app.models.servicing import CollectionCase
            mine = (await db.execute(select(func.count(CollectionCase.id)).where(CollectionCase.status == "OPEN",
                                                                                 CollectionCase.assigned_to == current_user.id))).scalar_one()
            kpis.insert(0, {"key": "my_cases", "label": "My overdue accounts", "value": mine, "format": "number", "href": "/collections"})
    role_panel = None  # FR-DSH-002 / FR-DSH-004 (phase 8)
    if current_user.role_code == "LOANOFF":
        from app.services.dashboards import officer
        role_panel = await officer(db, current_user.id)
    elif current_user.role_code == "CASHIER":
        from app.services.dashboards import cashier
        role_panel = await cashier(db, current_user.id, branch_scope(current_user), currency.upper())
    return ok(
        {
            "kpis": kpis,
            "role_panel": role_panel,
            "series": portfolio["trend"] if portfolio else [],
            "portfolio": portfolio,
            "recent_activity": [
                {"action": a.action, "entity_type": a.entity_type, "entity_id": a.entity_id, "created_at": a.created_at.isoformat()}
                for a in recent
            ],
        }
    )
