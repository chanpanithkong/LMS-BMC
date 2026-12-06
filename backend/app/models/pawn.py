"""PWN — pawn-backed loans (§6.23, WF-14, FR-PWN-001..007). Phase 7.

Each pawned item is a collateral_assets row (movements in collateral_movements); a pawn ticket owns one loan account
(C5 simple-interest bullet) so interest, payments, penalties, the ledger and the GL use the normal servicing core.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

ITEM_CATEGORIES = ("JEWELLERY", "ELECTRONICS", "MOTORCYCLE", "VEHICLE", "EQUIPMENT", "OTHER")
INSPECTION_TRANSITIONS = {"INSPECTED": ["VALUED", "REJECTED"], "VALUED": ["TICKETED", "REJECTED"], "TICKETED": [], "REJECTED": []}
# A ticket is ACTIVE until redeemed; after maturity + grace the BR-PWN-001 process: notice -> holding period -> disposal.
TICKET_TRANSITIONS = {
    "ACTIVE": ["REDEEMED", "NOTICE_SENT"],
    "NOTICE_SENT": ["REDEEMED", "ACTIVE", "DISPOSAL_PENDING"],
    "DISPOSAL_PENDING": ["NOTICE_SENT", "DISPOSAL_APPROVED", "REDEEMED"],
    "DISPOSAL_APPROVED": ["DISPOSED"],
    "REDEEMED": [], "DISPOSED": [],
}
DISPOSAL_TRANSITIONS = {"PENDING_APPROVAL": ["APPROVED", "REJECTED"], "APPROVED": ["SOLD"], "REJECTED": [], "SOLD": []}


class PawnInspection(Base, UUIDMixin, TimestampMixin):
    """FR-PWN-001 inspection (CLTOFF) and valuation approval by the branch manager (another user)."""

    __tablename__ = "pawn_inspections"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_products.id"), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="INSPECTED", nullable=False, index=True)
    # [{asset_id, category, description, serial, weight_g, purity, condition, photo_document_ids, proposed_value, approved_value}]
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    proposed_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    approved_total: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    valued_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    valued_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    valuation_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class PawnTicket(Base, UUIDMixin, TimestampMixin):
    """FR-PWN-002..006. The numbered ticket; the debt itself is the linked loan account."""

    __tablename__ = "pawn_tickets"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    inspection_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("pawn_inspections.id"), nullable=False)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, unique=True)
    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(18), default="ACTIVE", nullable=False, index=True)
    principal: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    appraised_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    ltv_pct: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    maturity_date: Mapped[date] = mapped_column(Date, nullable=False)
    extensions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    seal_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    vault_location: Mapped[str] = mapped_column(String(120), nullable=False)
    # [{name, relationship, id_type, id_last4, id_hash}] — people the pledger authorised to redeem (FR-PWN-004)
    authorised_persons: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    notice_sent_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notice_channel: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    holding_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    redeemed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    redemption: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)  # identity check + acknowledgement
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)  # extensions, releases


class PawnDisposal(Base, UUIDMixin, TimestampMixin):
    """FR-PWN-006 / BR-PWN-001: disposal of unredeemed items — approval, sale, proceeds applied, surplus/deficit."""

    __tablename__ = "pawn_disposals"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("pawn_tickets.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(18), default="PENDING_APPROVAL", nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    outstanding_at_request: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    minimum_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sale_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    sale_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    buyer: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    repayment_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    surplus: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)  # held unapplied, payable to the pledger
    deficit: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)  # still owed on the loan


class PawnIncident(Base, UUIDMixin, TimestampMixin):
    """WF-14 alternative: item missing or damaged in custody — incident record and escalation."""

    __tablename__ = "pawn_incidents"

    asset_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("collateral_assets.id"), nullable=False, index=True)
    ticket_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # MISSING / DAMAGED
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False, index=True)  # OPEN / RESOLVED
    resolution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


class PawnVaultCount(Base, UUIDMixin, TimestampMixin):
    """FR-PWN-007: periodic count of sealed items in the vault against open tickets (two people)."""

    __tablename__ = "pawn_vault_counts"

    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    count_date: Mapped[date] = mapped_column(Date, nullable=False)
    second_counter_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    counted: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)  # seal numbers found
    expected: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    missing: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    unexpected: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)  # MATCHED / DIFFERENCES
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
