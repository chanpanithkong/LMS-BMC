"""Data migration (§20.7, AC-19): batches of legacy borrowers and active loans loaded as opening balances."""
import uuid
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import Date, DateTime, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

# VALIDATED -> POSTED -> SIGNED_OFF; VALIDATED -> CANCELLED
MIGRATION_TRANSITIONS = {"VALIDATED": {"POSTED", "CANCELLED"}, "POSTED": {"SIGNED_OFF"}}


class MigrationBatch(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "migration_batches"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    cutover_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="VALIDATED", nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_map: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)       # validated rows with status/messages
    summary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)          # counts and legacy totals
    posted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    signed_off_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    signed_off_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
