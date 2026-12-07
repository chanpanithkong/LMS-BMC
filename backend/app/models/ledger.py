"""DISB (§6.10), LOAN ledger (§6.13, §11), PAY (§6.12), cashier sessions (§12.6) and end of day (§20.4).

The loan transaction ledger is append-only and is the source of truth for balances (BR-LOAN-002);
LoanBalance is a cache written in the same database transaction and verified at end of day.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

ZERO = Decimal("0")

# WF-07. Cash: AUTHORISED -> CONFIRMED. Bank transfer: AUTHORISED -> TRANSFER_PENDING -> CONFIRMED / FAILED.
DISBURSEMENT_TRANSITIONS = {
    "REQUESTED": ["AUTHORISED", "CANCELLED"],
    "AUTHORISED": ["TRANSFER_PENDING", "CONFIRMED", "FAILED", "CANCELLED"],
    "TRANSFER_PENDING": ["CONFIRMED", "FAILED"],
    "CONFIRMED": ["REVERSED"],
    "FAILED": [], "CANCELLED": [], "REVERSED": [],
}
OPEN_DISBURSEMENT = ("REQUESTED", "AUTHORISED", "TRANSFER_PENDING")
PAYMENT_METHODS = ("CASH", "BANK_TRANSFER", "WALLET")

# §11.2 default waterfall (A-06, D-05).
DEFAULT_WATERFALL = {"components": ["PENALTY", "FEE", "INTEREST", "PRINCIPAL"], "installments": "OLDEST_FIRST",
                     "advance": "HOLD_UNAPPLIED"}


class Disbursement(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "disbursements"

    reference: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(18), default="REQUESTED", nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)  # CASH / BANK_TRANSFER
    value_date: Mapped[date] = mapped_column(Date, nullable=False)
    recipient_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    recipient_account: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    recipient_bank: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    fees: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)  # [{code, basis, rate, amount}]
    fee_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    net_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    authorised_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    authorised_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    external_reference: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    cashier_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    confirmed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reversal_requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversal_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reversed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # Phase 9 refinancing (FR-RST-009): part of the gross amount settles the old loan instead of being paid out.
    refinance_loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    payoff_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, server_default="0", nullable=False)


class LoanInstallment(Base, UUIDMixin, TimestampMixin):
    """Active schedule rows (repayment_installments). Paid amounts are derived from allocations and kept here as cache."""

    __tablename__ = "loan_installments"
    __table_args__ = (UniqueConstraint("loan_id", "schedule_version", "no", name="uq_loan_installment"),)

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    schedule_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    no: Mapped[int] = mapped_column(Integer, nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_due_date: Mapped[date] = mapped_column(Date, nullable=False)
    principal: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    interest: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)      # charged against this installment
    penalty: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    principal_paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    interest_paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    fee_paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    penalty_paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    interest_accrued: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)  # accrued, not yet billed
    # Interest already due that a modification moved onto this row (phase 5): it is paid here but never accrued or billed again.
    carried_interest: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, server_default="0", nullable=False)
    billed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # interest moved accrued -> due


class LoanTransaction(Base, UUIDMixin, TimestampMixin):
    """§11.1 append-only ledger row. Components: PRINCIPAL, INTEREST_ACCRUED, INTEREST_DUE, FEE, PENALTY, UNAPPLIED, WRITTEN_OFF (memo)."""

    __tablename__ = "loan_transactions"

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    txn_type: Mapped[str] = mapped_column(String(24), nullable=False)
    component: Mapped[str] = mapped_column(String(18), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)  # signed effect on the component balance
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    value_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    posting_date: Mapped[date] = mapped_column(Date, nullable=False)
    installment_no: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    reversal_of_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)


class LoanBalance(Base, UUIDMixin, TimestampMixin):
    """loan_balances cache + servicing state (waterfall version, accrual position)."""

    __tablename__ = "loan_balances"

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), unique=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    principal_disbursed: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    principal_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    interest_accrued: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    interest_due: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    interest_paid: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    fees_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    penalties_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    unapplied: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    amount_received: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    written_off: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, server_default="0", nullable=False)  # memo (WF-15)
    waterfall: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    schedule_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    accrued_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    activated_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    schedule_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)  # effective date of the current schedule version
    last_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # FR-ACC-006 (phase 8): accounting recognition state; interest accrues contractually but income goes to suspense
    accrual_suspended: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)


class LoanBalanceSnapshot(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "loan_balance_snapshots"
    __table_args__ = (UniqueConstraint("loan_id", "business_date", name="uq_loan_snapshot"),)

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    business_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    principal_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    interest_accrued: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    interest_due: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    fees_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    penalties_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    unapplied: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    amount_overdue: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    dpd: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CashierSession(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "cashier_sessions"

    reference: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", nullable=False, index=True)  # OPEN / PENDING_REVIEW / CLOSED
    opening_float: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    counted: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    expected: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    variance: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    denominations: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    close_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    variance_journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


class Repayment(Base, UUIDMixin, TimestampMixin):
    """repayment_transactions. method UNAPPLIED marks an internal application of held unapplied funds (no cash)."""

    __tablename__ = "repayments"

    receipt_no: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    value_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    external_reference: Mapped[Optional[str]] = mapped_column(String(80), nullable=True, index=True)
    payer_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(14), default="COMPLETED", nullable=False, index=True)  # COMPLETED / REVERSED / SUPERSEDED
    kind: Mapped[str] = mapped_column(String(12), default="REGULAR", server_default="REGULAR", nullable=False)  # REGULAR / SETTLEMENT / PREPAYMENT
    unapplied_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=ZERO, nullable=False)
    cashier_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    backdate_approval_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    print_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reversed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    balances_after: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)

    allocations: Mapped[list["RepaymentAllocation"]] = relationship(cascade="all, delete-orphan", order_by="RepaymentAllocation.created_at")


class RepaymentAllocation(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "repayment_allocations"

    repayment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("repayments.id", ondelete="CASCADE"), nullable=False, index=True)
    installment_no: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    component: Mapped[str] = mapped_column(String(12), nullable=False)  # PENALTY / FEE / INTEREST / PRINCIPAL / UNAPPLIED
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ReversalRequest(Base, UUIDMixin, TimestampMixin):
    """payment_reversals (WF-09): request -> approval by another user -> execution."""

    __tablename__ = "reversal_requests"

    repayment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("repayments.id"), nullable=False, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    reason_code: Mapped[str] = mapped_column(String(20), nullable=False)  # WRONG_LOAN, WRONG_AMOUNT, RETURNED, DUPLICATE, OTHER
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False, index=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class BackdateApproval(Base, UUIDMixin, TimestampMixin):
    """FR-PAY-009: a manager pre-approves one payment value-dated beyond the backdating window."""

    __tablename__ = "backdate_approvals"

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    value_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    used_by_repayment_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


class IdempotencyRecord(Base, UUIDMixin, TimestampMixin):
    """§15.1: same key + same body returns the stored response; same key + different body -> IDEMPOTENCY_CONFLICT."""

    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("key", "user_id", "scope", name="uq_idempotency"),)

    key: Mapped[str] = mapped_column(String(80), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scope: Mapped[str] = mapped_column(String(120), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)


class EodRun(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "eod_runs"

    business_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), default="RUNNING", nullable=False)  # RUNNING / COMPLETED / FAILED
    loans_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
