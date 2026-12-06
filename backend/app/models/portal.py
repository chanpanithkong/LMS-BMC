"""Borrower self-service portal (phase 7): staff enrol a borrower; the borrower signs in with the registered phone and a
one-time code sent by SMS, and sees their loans, schedule, statements and receipts (read-only)."""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin

PORTAL_TRANSITIONS = {"ACTIVE": ["REVOKED"], "REVOKED": ["ACTIVE"]}


class PortalAccount(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "portal_accounts"

    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), unique=True, nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # normalised (digits, leading 0)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE", nullable=False, index=True)
    token_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # bumped on revoke / sign-out everywhere
    failed_codes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)


class PortalOtp(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "portal_otps"

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("portal_accounts.id"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
