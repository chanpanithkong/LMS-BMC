"""Approval limits by action and time-bound delegation (FR-AUTH-006, BR-SEC-003). Phase 8.

Actions and where a user's own limit comes from:
    LOAN_APPROVAL   users.approval_limit_usd / approval_limit_khr (in the loan currency)
    RESTRUCTURE     users.action_limits["RESTRUCTURE"], else approval_limit_usd (USD equivalent of principal outstanding)
    WAIVER          users.action_limits["WAIVER"], else the role's waiver limit in settings (USD)
    WRITE_OFF, REVERSAL, EXCEPTION   users.action_limits[action] (USD); no entry = no amount limit
A delegation lends the delegator's own limit for the listed actions between two dates; the delegate's permissions do not
change, and the higher of the two limits applies. Owner and the bootstrap administrator have no amount limits.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import AppException
from app.models.auth import User
from app.models.finance import ApprovalDelegation

UNLIMITED_ROLES = ("SUPER_ADMIN", "OWNER")


def _max(a: Optional[Decimal], b: Optional[Decimal]) -> Optional[Decimal]:
    return None if a is None or b is None else max(a, b)


async def own_limit(db: AsyncSession, user: User, role_code: str, action: str, currency: str = "USD") -> Optional[Decimal]:
    if role_code == "SUPER_ADMIN":
        return None
    custom = (user.action_limits or {}).get(action)
    if action == "LOAN_APPROVAL":  # the product approval matrix escalates above it, Owner included
        return Decimal(str(user.approval_limit_usd if currency == "USD" else user.approval_limit_khr))
    if action == "WAIVER":
        if custom not in (None, ""):
            return Decimal(str(custom))
        from app.api.v1.fees import waiver_limit
        return await waiver_limit(db, role_code)
    if role_code in UNLIMITED_ROLES:
        return None
    if custom not in (None, ""):
        return Decimal(str(custom))
    if action == "RESTRUCTURE":
        return Decimal(str(user.approval_limit_usd or 0))
    return None


async def active_delegations(db: AsyncSession, to_user_id, on: Optional[date] = None) -> list[ApprovalDelegation]:
    d = on or date.today()
    return list((await db.execute(select(ApprovalDelegation).where(
        ApprovalDelegation.to_user_id == to_user_id, ApprovalDelegation.status == "ACTIVE",
        ApprovalDelegation.starts_on <= d, ApprovalDelegation.ends_on >= d))).scalars().all())


async def limit_for(db: AsyncSession, current_user, action: str, currency: str = "USD") -> Optional[Decimal]:
    """The user's effective limit for an action today (None = no amount limit)."""
    limit = await own_limit(db, current_user.user, current_user.role_code, action, currency)
    if limit is None:
        return None
    for dl in await active_delegations(db, current_user.id):
        if action not in (dl.actions or []):
            continue
        frm = (await db.execute(select(User).where(User.id == dl.from_user_id).options(selectinload(User.role)))).scalar_one_or_none()
        if frm is None or not frm.is_active:
            continue
        role = frm.role.code if frm.role else ""
        limit = _max(limit, await own_limit(db, frm, role, action, currency))
    return limit


async def check(db: AsyncSession, current_user, action: str, amount: Decimal, currency: str = "USD", what: str = "The amount") -> None:
    limit = await limit_for(db, current_user, action, currency)
    if limit is not None and Decimal(amount) > limit:
        raise AppException(403, "APPROVAL_LIMIT_EXCEEDED",
                           f"{what} ({Decimal(amount):,.2f} {currency}) exceeds your {action.replace('_', ' ').lower()} limit ({limit:,.2f} {currency})",
                           "ចំនួនលើសដែនកំណត់អនុម័តរបស់អ្នក")
