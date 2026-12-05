"""ORG module: currencies, exchange rates, business-day calendars (LMS-SRS-001 §6.2)."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DDL, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.auth import AuditLog
from app.models.base import JSONType, TimestampMixin, UUIDMixin


class Currency(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-003: USD 2 decimals, KHR 0 decimals (BR-CALC-003)."""

    __tablename__ = "currencies"

    code: Mapped[str] = mapped_column(String(3), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(60), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    symbol: Mapped[str] = mapped_column(String(5), nullable=False)
    decimals: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ExchangeRate(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-004: effective-dated rates with source and user. Rows are never edited; a new row supersedes."""

    __tablename__ = "exchange_rates"
    __table_args__ = (UniqueConstraint("from_currency", "to_currency", "effective_date", name="uq_rate_day"),)

    from_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    to_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


class HolidayCalendar(Base, UUIDMixin, TimestampMixin):
    """FR-ORG-005: weekend definition per calendar; holidays entered yearly, never hard-coded."""

    __tablename__ = "holiday_calendars"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    # ISO weekday numbers (Mon=1 .. Sun=7) treated as non-business days
    weekend_days: Mapped[list[int]] = mapped_column(JSONType, default=lambda: [6, 7], nullable=False)
    # Years whose holiday list has been entered and confirmed complete
    confirmed_years: Mapped[list[int]] = mapped_column(JSONType, default=list, nullable=False)

    holidays: Mapped[list["Holiday"]] = relationship(back_populates="calendar", cascade="all, delete-orphan")


class Holiday(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("calendar_id", "holiday_date", name="uq_holiday_day"),)

    calendar_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("holiday_calendars.id", ondelete="CASCADE"), nullable=False)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    calendar: Mapped[HolidayCalendar] = relationship(back_populates="holidays")


# FR-AUD-003 / AT-AUD-01: the database itself refuses UPDATE and DELETE on audit_logs.
_SQLITE_TRIGGERS = [
    "CREATE TRIGGER IF NOT EXISTS audit_logs_no_update BEFORE UPDATE ON audit_logs "
    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;",
    "CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete BEFORE DELETE ON audit_logs "
    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;",
]
_PG_TRIGGER = [
    "CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$ "
    "BEGIN RAISE EXCEPTION 'audit_logs is append-only'; END; $$ LANGUAGE plpgsql;",
    "DROP TRIGGER IF EXISTS audit_logs_no_change ON audit_logs;",
    "CREATE TRIGGER audit_logs_no_change BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();",
]
for _sql in _SQLITE_TRIGGERS:
    event.listen(AuditLog.__table__, "after_create", DDL(_sql).execute_if(dialect="sqlite"))
for _sql in _PG_TRIGGER:
    event.listen(AuditLog.__table__, "after_create", DDL(_sql).execute_if(dialect="postgresql"))
