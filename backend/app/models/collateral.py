"""CLT module: collateral register, valuations, links, custody and guarantors (LMS-SRS-001 §6.10)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

COLLATERAL_TYPES = ("LAND_TITLE", "VEHICLE", "MOTORCYCLE", "JEWELLERY", "EQUIPMENT", "DEPOSIT", "ELECTRONICS", "OTHER")
MOVABLE_TYPES = ("VEHICLE", "MOTORCYCLE", "JEWELLERY", "EQUIPMENT", "LAND_TITLE")  # land titles: the title document is held
VALUATION_METHODS = ("MARKET_COMPARISON", "PURCHASE_PRICE", "APPRAISER_REPORT", "WEIGHT_PURITY")

# §6.10 collateral statuses. Seized/Disposed only through a legally validated process (V-04): not exposed in phase 3.
COLLATERAL_TRANSITIONS = {
    "REGISTERED": ["UNDER_VERIFICATION", "ACCEPTED"],
    "UNDER_VERIFICATION": ["ACCEPTED", "REGISTERED"],
    "ACCEPTED": ["PLEDGED", "RELEASED"],
    "PLEDGED": ["IN_CUSTODY", "RELEASE_AUTHORISED", "SUBSTITUTED", "ACCEPTED"],
    "IN_CUSTODY": ["RELEASE_AUTHORISED", "SUBSTITUTED", "ACCEPTED", "DISPOSED"],  # DISPOSED: pawn BR-PWN-001 process only
    "RELEASE_AUTHORISED": ["RELEASED", "DISPOSED"],  # DISPOSED: a pawn sale that settled the loan
    "RELEASED": [],
    "SUBSTITUTED": [],
    "DISPOSED": [],
}


class CollateralAsset(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "collateral_assets"
    __table_args__ = (UniqueConstraint("collateral_type", "identifier", name="uq_collateral_identifier"),)  # BR-CLT-001

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    collateral_type: Mapped[str] = mapped_column(String(20), nullable=False)
    identifier: Mapped[str] = mapped_column(String(80), nullable=False)  # plate number, title reference, serial ...
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner_name: Mapped[str] = mapped_column(String(160), nullable=False)
    owner_borrower_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), nullable=True, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id"), nullable=False, index=True)
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="REGISTERED", nullable=False, index=True)
    # FR-CLT-002
    verification_result: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)  # VERIFIED / FAILED
    verification_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # FR-CLT-003 (latest valuation, denormalised)
    current_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)
    valued_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    # FR-CLT-007 cross-collateralisation
    cross_collateral_approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    cross_collateral_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # FR-CLT-006 release
    release_requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    release_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    release_exception: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    release_authorised_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    release_receipt: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)

    valuations: Mapped[list["CollateralValuation"]] = relationship(cascade="all, delete-orphan", order_by="CollateralValuation.valuation_date.desc()")
    links: Mapped[list["CollateralLink"]] = relationship(cascade="all, delete-orphan", order_by="CollateralLink.created_at")
    movements: Mapped[list["CollateralMovement"]] = relationship(cascade="all, delete-orphan", order_by="CollateralMovement.moved_at")


class CollateralValuation(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "collateral_valuations"

    asset_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("collateral_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    valuation_date: Mapped[date] = mapped_column(Date, nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    valuer: Mapped[str] = mapped_column(String(160), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class CollateralLink(Base, UUIDMixin, TimestampMixin):
    """FR-CLT-004: pledge of an asset to an application and, after approval, its loan."""

    __tablename__ = "collateral_links"

    asset_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("collateral_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id"), nullable=False, index=True)
    loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=True, index=True)
    pledged_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="PROPOSED", nullable=False)  # PROPOSED / PLEDGED / RELEASED / SUBSTITUTED
    cross_collateral: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class CollateralMovement(Base, UUIDMixin, TimestampMixin):
    """FR-CLT-005: custody in / transfer / out with responsible person."""

    __tablename__ = "collateral_movements"

    asset_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("collateral_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    movement: Mapped[str] = mapped_column(String(10), nullable=False)  # IN / TRANSFER / OUT
    from_location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    to_location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    responsible: Mapped[str] = mapped_column(String(160), nullable=False)
    moved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Guarantor(Base, UUIDMixin, TimestampMixin):
    """FR-CLT-009: guarantor person; identification stored encrypted like borrowers (BR-SEC-004)."""

    __tablename__ = "guarantors"

    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id"), nullable=False, index=True)
    borrower_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), nullable=True)
    name_en: Mapped[str] = mapped_column(String(160), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    occupation: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    monthly_income: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    id_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    id_number_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    id_last4: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)

    links: Mapped[list["GuaranteeLink"]] = relationship(cascade="all, delete-orphan", order_by="GuaranteeLink.created_at")


class GuaranteeLink(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "guarantee_links"

    guarantor_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("guarantors.id", ondelete="CASCADE"), nullable=False, index=True)
    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id"), nullable=False, index=True)
    loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=True, index=True)
    relationship_: Mapped[str] = mapped_column("relationship", String(60), nullable=False)
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)  # None = full guarantee
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    scope: Mapped[str] = mapped_column(String(12), default="FULL", nullable=False)  # FULL / LIMITED
    status: Mapped[str] = mapped_column(String(12), default="PROPOSED", nullable=False)  # PROPOSED / APPROVED / ACTIVE / RELEASED / REJECTED
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    released_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    release_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
