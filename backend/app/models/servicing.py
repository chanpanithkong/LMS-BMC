"""Phase 5 — servicing and control (§21.6): collections (COLL), charges and waivers (PEN), settlement, prepayment,
closure and refunds (CLS), loan modifications (RST) and borrower communications (NTF).

DPD history is the daily loan_balance_snapshots table (BR-COLL-001); buckets and PAR are derived from it.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

ZERO = Decimal("0")

CONTACT_CHANNELS = ("PHONE", "VISIT", "SMS", "LETTER", "EMAIL", "OTHER")
CONTACT_PERSONS = ("BORROWER", "CO_BORROWER", "GUARANTOR", "REFERENCE", "OTHER")
THIRD_PARTIES = ("REFERENCE", "OTHER")  # FR-COLL-009: debt is not disclosed to them without recorded consent
CONTACT_OUTCOMES = ("REACHED", "NO_ANSWER", "PROMISE", "REFUSED", "WRONG_NUMBER", "PAID", "OTHER")
MODIFICATION_TYPES = ("RESCHEDULE", "EXTENSION", "RATE_AMENDMENT", "RESTRUCTURE", "REFINANCE")
EXECUTABLE_TYPES = ("RESCHEDULE", "EXTENSION", "RATE_AMENDMENT", "RESTRUCTURE")  # refinancing is a new loan (phase 9)
# System schedule versions recorded as executed modifications (phase 9): contractual index resets and later tranches.
# They are not restructurings for classification.
SYSTEM_MOD_TYPES = ("RATE_RESET", "TRANCHE")
MODIFICATION_TRANSITIONS = {
    "PENDING_APPROVAL": ["APPROVED", "REJECTED", "CANCELLED"],
    "APPROVED": ["ACCEPTED", "CANCELLED"],
    "ACCEPTED": ["EXECUTED", "CANCELLED"],
    "EXECUTED": [], "REJECTED": [], "CANCELLED": [],
}
OVERDUE_TREATMENTS = ("KEEP_DUE", "SPREAD", "CAPITALISE")


# ----------------------------------------------------------------------------- collections (§6.15)
class CollectionCase(Base, UUIDMixin, TimestampMixin):
    """One open case per delinquent loan; closed when the loan returns to current or closes."""

    __tablename__ = "collection_cases"

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False, index=True)  # OPEN / CLOSED
    opened_on: Mapped[date] = mapped_column(Date, nullable=False)
    closed_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    close_reason: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    assigned_to: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    assigned_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    assignment_mode: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # RULE / MANUAL
    dpd: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_dpd: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bucket: Mapped[str] = mapped_column(String(12), default="CURRENT", nullable=False)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_follow_up: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class CollectionContact(Base, UUIDMixin, TimestampMixin):
    """FR-COLL-005 contact history (restricted to collections:view)."""

    __tablename__ = "collection_contacts"

    case_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("collection_cases.id"), nullable=True, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    contacted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    person_type: Mapped[str] = mapped_column(String(12), nullable=False)
    person_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    outcome: Mapped[str] = mapped_column(String(14), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    next_follow_up: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    third_party_consent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    outside_hours: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # recorded with supervisor override only


class PromiseToPay(Base, UUIDMixin, TimestampMixin):
    """FR-COLL-006: fulfilment is tracked automatically from repayments with value dates from made_on to promised_date."""

    __tablename__ = "promises_to_pay"

    case_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    made_on: Mapped[date] = mapped_column(Date, nullable=False)
    promised_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False, index=True)  # PENDING/KEPT/BROKEN/CANCELLED
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    evaluated_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


# ----------------------------------------------------------------------------- charges (§6.17)
class PenaltyCharge(Base, UUIDMixin, TimestampMixin):
    """Running charge per installment and kind, recalculated from payment history (FR-PEN-008).
    `charged` is the net amount posted (waived amounts stay counted as charged)."""

    __tablename__ = "penalty_charges"
    __table_args__ = (UniqueConstraint("loan_id", "schedule_version", "installment_no", "kind", name="uq_penalty_charge"),)

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    schedule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    installment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(18), nullable=False)  # PENALTY_INTEREST / LATE_FEE
    charged: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    waived: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    calculated_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    rule: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)  # rule version used (BR-PEN-001)


class ChargeWaiver(Base, UUIDMixin, TimestampMixin):
    """FR-PEN-007: waiver of fees or penalties with reason and approval within limits."""

    __tablename__ = "charge_waivers"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    schedule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    installment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    component: Mapped[str] = mapped_column(String(8), nullable=False)  # FEE / PENALTY
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False, index=True)  # PENDING/APPROVED/REJECTED
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


# ----------------------------------------------------------------------------- settlement, closure, refunds (§6.16)
class SettlementQuote(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "settlement_quotes"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    quote_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    treatment: Mapped[str] = mapped_column(String(20), nullable=False)
    components: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE", nullable=False)  # ACTIVE / USED / SUPERSEDED / EXPIRED
    repayment_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


class Refund(Base, UUIDMixin, TimestampMixin):
    """FR-PAY-011: refund of unapplied credit: request -> approval by a different user -> pay-out (cash needs a session)."""
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __tablename__ = "refunds"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    method: Mapped[str] = mapped_column(String(14), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="REQUESTED", nullable=False, index=True)  # REQUESTED/APPROVED/PAID/REJECTED
    external_reference: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cashier_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


# ----------------------------------------------------------------------------- modifications (§6.14, WF-11)
class LoanModification(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "loan_modifications"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    mod_type: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(18), default="PENDING_APPROVAL", nullable=False, index=True)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    new_installments: Mapped[int] = mapped_column(Integer, nullable=False)  # remaining installments after the change
    new_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    grace_periods: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    overdue_treatment: Mapped[str] = mapped_column(String(12), nullable=False)
    comparison: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)  # before / after (FR-RST-003)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    accepted_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    acceptance_method: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # WET_SIGNATURE / ELECTRONIC / THUMBPRINT
    accepted_recorded_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    executed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    from_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    to_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    old_terms: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    new_terms: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    dpd_before: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


# ----------------------------------------------------------------------------- communications (§6.20)
class MessageTemplate(Base, UUIDMixin, TimestampMixin):
    """FR-NTF-004 bilingual message templates; {{placeholders}} are filled from the event."""

    __tablename__ = "message_templates"
    __table_args__ = (UniqueConstraint("code", "channel", "language", name="uq_message_template"),)

    code: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(8), nullable=False)  # EMAIL / SMS
    language: Mapped[str] = mapped_column(String(2), nullable=False)  # EN / KM
    subject: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # contractual notices ignore opt-outs
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class BorrowerConsent(Base, UUIDMixin, TimestampMixin):
    """FR-NTF-005 consent and channel preferences; FR-COLL-009 consent to contact references."""

    __tablename__ = "borrower_consents"

    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), unique=True, nullable=False)
    language: Mapped[str] = mapped_column(String(2), default="KM", nullable=False)
    sms_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reminders_opt_out: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # non-mandatory messages
    references_consent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    consent_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    evidence: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


class Communication(Base, UUIDMixin, TimestampMixin):
    """FR-NTF-006/007: one row per message with delivery status and retries; event_key prevents duplicates."""

    __tablename__ = "communications"

    borrower_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    event_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    template_code: Mapped[str] = mapped_column(String(30), nullable=False)
    channel: Mapped[str] = mapped_column(String(8), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    recipient: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    subject: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(8), default="QUEUED", nullable=False, index=True)  # QUEUED/SENT/FAILED/BLOCKED
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# ----------------------------------------------------------------------------- write-off and recovery (WF-15, phase 7)
WRITE_OFF_TRANSITIONS = {
    "PENDING_APPROVAL": ["EXECUTED", "REJECTED", "CANCELLED"],
    "EXECUTED": [], "REJECTED": [], "CANCELLED": [],
}
WRITE_OFF_METHODS = ("ALLOWANCE", "DIRECT")


class WriteOff(Base, UUIDMixin, TimestampMixin):
    """WF-15: proposal with collection history -> Owner approval (another user) -> write-off transactions and journals.
    Recoveries afterwards are repayments of kind RECOVERY (Dr cash / Cr recoveries income; memo reduced)."""

    __tablename__ = "write_offs"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(18), default="PENDING_APPROVAL", nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)  # ALLOWANCE / DIRECT (§11.6 example 7)
    dpd: Mapped[int] = mapped_column(Integer, nullable=False)
    threshold_days: Mapped[int] = mapped_column(Integer, nullable=False)
    below_threshold: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    proposed_amounts: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    collection_history: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    amounts: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)  # written off at execution
    total: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    value_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
