"""Payment gateway integration (phase 7). Provider-neutral: any wallet or bank that can send a signed webhook.

A provider posts payment events to /gateway/webhooks/{code}, signed with HMAC-SHA256 over "{timestamp}.{raw body}".
Each event becomes a gateway_payments row. A payment whose reference names an active loan is posted as an ordinary
repayment (method = the provider's channel, external reference = the provider's transaction id); anything else waits
in the unmatched queue for staff to match it to a loan or mark it returned to the payer. Settlement statements from the
provider are reconciled against the received payments.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

# RECEIVED is transient. POSTED: repayment recorded. UNMATCHED: waiting for staff. REFUNDED: refunded to the payer outside
# the system. PROVIDER_REVERSED: the provider reversed a posted payment; the repayment must be reversed through FR-PAY-010.
GATEWAY_PAYMENT_TRANSITIONS = {
    "UNMATCHED": ["POSTED", "REFUNDED"],
    "POSTED": ["PROVIDER_REVERSED"],
    "REFUNDED": [], "PROVIDER_REVERSED": [],
}
UNMATCHED_REASONS = ("NO_REFERENCE", "NO_LOAN", "AMBIGUOUS", "LOAN_NOT_ACTIVE", "CURRENCY_MISMATCH", "AUTO_POST_OFF",
                     "PERIOD_CLOSED", "INVALID_AMOUNT", "DUPLICATE_REFERENCE")


class PaymentProvider(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "payment_providers"

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)  # WALLET / BANK_TRANSFER: the repayment channel
    secret_enc: Mapped[str] = mapped_column(Text, nullable=False)    # webhook signing secret, encrypted at rest
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_post: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_event_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class GatewayPayment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "gateway_payments"
    __table_args__ = (UniqueConstraint("provider_id", "event_id", name="uq_gateway_event"),)

    provider_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("payment_providers.id"), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(80), nullable=False)
    transaction_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    reference: Mapped[Optional[str]] = mapped_column(String(80), nullable=True, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    value_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    payer_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    payer_account: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(18), nullable=False, index=True)
    unmatched_reason: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    match_method: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)  # AUTO / MANUAL
    loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=True, index=True)
    branch_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    repayment_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    handled_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    handled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    settlement_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class GatewaySettlement(Base, UUIDMixin, TimestampMixin):
    """A provider's settlement statement for one day, reconciled against the payments received."""

    __tablename__ = "gateway_settlements"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    provider_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("payment_providers.id"), nullable=False, index=True)
    settlement_date: Mapped[date] = mapped_column(Date, nullable=False)
    statement_reference: Mapped[str] = mapped_column(String(80), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)  # [{transaction_id, amount}]
    gross: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    fees: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    net: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    system_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    matched: Mapped[int] = mapped_column(nullable=False, default=0)
    missing_in_statement: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    missing_in_system: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    amount_differences: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)  # MATCHED / DIFFERENCES
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
