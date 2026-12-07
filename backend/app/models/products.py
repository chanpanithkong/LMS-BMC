"""PRD module: versioned loan products (LMS-SRS-001 §6.5)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

PRODUCT_TYPES = ("PERSONAL", "BUSINESS", "EMPLOYEE", "SECURED", "UNSECURED", "INSTALLMENT", "BULLET", "PAWN_BACKED")
# FR-PRD-009 / BR-PRD-002
VERSION_TRANSITIONS = {
    "DRAFT": ["PENDING_APPROVAL"],
    "PENDING_APPROVAL": ["ACTIVE", "REJECTED", "DRAFT"],
    "REJECTED": ["DRAFT"],
    "ACTIVE": ["SUPERSEDED"],
    "SUPERSEDED": [],
}


class LoanProduct(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "loan_products"

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    product_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE", nullable=False)  # ACTIVE / RETIRED
    retired_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    versions: Mapped[list["LoanProductVersion"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="LoanProductVersion.version_no.desc()")


class LoanProductVersion(Base, UUIDMixin, TimestampMixin):
    """Every lending parameter lives here (BR-PRD-001); ACTIVE and SUPERSEDED versions are immutable."""

    __tablename__ = "loan_product_versions"
    __table_args__ = (UniqueConstraint("product_id", "version_no", name="uq_product_version"),)

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_products.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    change_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # FR-PRD-002: {"USD": {"min": "100", "max": "5000"}, "KHR": {...}}
    limits: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    min_term: Mapped[int] = mapped_column(Integer, nullable=False)
    max_term: Mapped[int] = mapped_column(Integer, nullable=False)

    # FR-PRD-003
    interest_method: Mapped[str] = mapped_column(String(10), nullable=False)
    rate_type: Mapped[str] = mapped_column(String(10), default="FIXED", nullable=False)
    rate_unit: Mapped[str] = mapped_column(String(8), default="ANNUAL", nullable=False)  # ANNUAL / MONTHLY
    default_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    min_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    max_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    rate_index: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    rate_margin: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4), nullable=True)
    day_count: Mapped[str] = mapped_column(String(8), nullable=False)

    # FR-PRD-004
    frequencies: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    amortisations: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    grace_types: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    max_grace_periods: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    business_day_rule: Mapped[str] = mapped_column(String(20), default="FOLLOWING", nullable=False)
    khr_rounding_increment: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 0), nullable=True)

    # FR-PRD-005..008 (structured JSON, validated by the router)
    fees: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    penalty: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    collateral: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    guarantor: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    eligibility: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    approval_matrix: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    required_documents: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    early_repayment: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    rescheduling: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    delinquency: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    # Phase 9 (FR-DISB-008): {"tranches_allowed": bool, "max_tranches": int}
    disbursement: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)

    submitted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    product: Mapped[LoanProduct] = relationship(back_populates="versions")
