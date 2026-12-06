"""BOR module: borrower register (LMS-SRS-001 §6.4)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

BORROWER_TYPES = ("INDIVIDUAL", "BUSINESS")
BORROWER_STATUSES = ("PROSPECT", "ACTIVE", "INACTIVE", "BLACKLISTED", "DECEASED")
# FR-BOR-010. ACTIVE is set by loan approval (later phase); staff move between the rest.
BORROWER_TRANSITIONS = {
    "PROSPECT": ["ACTIVE", "INACTIVE", "BLACKLISTED", "DECEASED"],
    "ACTIVE": ["INACTIVE", "BLACKLISTED", "DECEASED"],
    "INACTIVE": ["PROSPECT", "ACTIVE", "BLACKLISTED", "DECEASED"],
    "BLACKLISTED": ["INACTIVE"],
    "DECEASED": [],
}
ID_TYPES = ("NATIONAL_ID", "PASSPORT", "FAMILY_BOOK", "RESIDENCE_BOOK", "DRIVING_LICENCE", "OTHER")


class Borrower(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "borrowers"

    customer_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    legacy_ref: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)  # §20.7 legacy number
    borrower_type: Mapped[str] = mapped_column(String(12), nullable=False)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), default="PROSPECT", nullable=False, index=True)
    status_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Individual: personal names. Business: legal name in name_en/name_km, trading name separate.
    name_en: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    name_km: Mapped[Optional[str]] = mapped_column(String(160), nullable=True, index=True)
    trading_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    preferred_lang: Mapped[str] = mapped_column(String(5), default="km", nullable=False)

    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    phone_alt: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    # FR-ORG-007: {house, street, village, commune, district, province} each with *_km
    address: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)

    occupation: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    employer: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    business_activity: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    registration_no: Mapped[Optional[str]] = mapped_column(String(60), nullable=True, index=True)
    tax_id: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)

    # FR-BOR-004: encrypted identification with keyed search hash; only the last 4 kept for masking.
    id_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    id_number_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    id_number_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    id_last4: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    id_issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    id_expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # FR-BOR-008: duplicate review (never merged)
    duplicate_review: Mapped[str] = mapped_column(String(12), default="NONE", nullable=False)  # NONE/PENDING/CONFIRMED/REJECTED
    duplicate_matches: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    duplicate_reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    duplicate_review_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    incomes: Mapped[list["BorrowerIncome"]] = relationship(cascade="all, delete-orphan", order_by="BorrowerIncome.created_at")
    liabilities: Mapped[list["BorrowerLiability"]] = relationship(cascade="all, delete-orphan", order_by="BorrowerLiability.created_at")
    contacts: Mapped[list["BorrowerContact"]] = relationship(cascade="all, delete-orphan", order_by="BorrowerContact.created_at")
    notes: Mapped[list["BorrowerNote"]] = relationship(cascade="all, delete-orphan", order_by="BorrowerNote.created_at.desc()")


class BorrowerIncome(Base, UUIDMixin, TimestampMixin):
    """FR-BOR-005: income records with frequency and evidence."""

    __tablename__ = "borrower_income_records"

    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id", ondelete="CASCADE"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    frequency: Mapped[str] = mapped_column(String(12), nullable=False)  # MONTHLY/WEEKLY/ANNUAL/SEASONAL
    evidence: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)


class BorrowerLiability(Base, UUIDMixin, TimestampMixin):
    """FR-BOR-005: existing liabilities (lender, outstanding, installment)."""

    __tablename__ = "borrower_liabilities"

    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id", ondelete="CASCADE"), nullable=False, index=True)
    lender: Mapped[str] = mapped_column(String(160), nullable=False)
    outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    installment: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    frequency: Mapped[str] = mapped_column(String(12), default="MONTHLY", nullable=False)


class BorrowerContact(Base, UUIDMixin, TimestampMixin):
    """FR-BOR-006: emergency contacts and authorised representatives."""

    __tablename__ = "borrower_contacts"

    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # EMERGENCY / REPRESENTATIVE
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    relationship_: Mapped[str] = mapped_column("relationship", String(60), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    position: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    id_last4: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    id_number_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class BorrowerNote(Base, UUIDMixin, TimestampMixin):
    """FR-BOR-012: internal notes, complaints and disputes."""

    __tablename__ = "borrower_notes"

    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # NOTE / COMPLAINT / DISPUTE
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="OPEN", nullable=False)  # OPEN / RESOLVED (notes: n/a)
    resolution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
