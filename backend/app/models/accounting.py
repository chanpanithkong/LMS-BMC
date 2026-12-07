"""ACC (§6.18, §12): chart of accounts, account mappings, accounting periods and immutable double-entry journals.

Contractual amounts live in the loan ledger (app.models.ledger); this module holds the accounting effect only (BR-ACC-002).
Posted journals are never edited: corrections are reversal journals (BR-ACC-004).
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin

ACCOUNT_TYPES = ("ASSET", "CONTRA_ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE", "MEMO")
# Debit-normal types: balance = debit - credit; the rest are credit-normal.
DEBIT_NORMAL = ("ASSET", "EXPENSE", "MEMO")

# Posting roles used by the automatic posting rules (§12.2). Each maps to an account (FR-ACC-002).
MAPPING_KEYS = {
    "CASH": "Cash on hand (cash payments and disbursements)",
    "BANK_TRANSFER": "Bank account (transfers)",
    "WALLET": "Bank account (wallet / mobile collections)",
    "LOAN_PRINCIPAL": "Loans receivable - principal",
    "INTEREST_RECEIVABLE": "Interest receivable (accrued and due)",
    "FEE_RECEIVABLE": "Fees receivable",
    "PENALTY_RECEIVABLE": "Penalties receivable",
    "INTEREST_INCOME": "Interest income",
    "FEE_INCOME": "Fee income",
    "PENALTY_INCOME": "Penalty income",
    "UNAPPLIED": "Unapplied borrower payments",
    "CASH_OVER_SHORT": "Cash over / short",
    "LOAN_LOSS_ALLOWANCE": "Allowance for loan losses",
    "WRITE_OFF_EXPENSE": "Write-off expense (direct method)",
    "RECOVERY_INCOME": "Recoveries of written-off loans",
    "WRITTEN_OFF_MEMO": "Memo: written-off loans",
    "WRITTEN_OFF_MEMO_CONTRA": "Memo contra: written-off loans",
    "MIGRATION_SUSPENSE": "Migration suspense",
    "INTEREST_SUSPENSE": "Interest in suspense (accrual suspended)",
    "FEE_SUSPENSE": "Fees in suspense (recognised on collection)",
    "PENALTY_SUSPENSE": "Penalties in suspense",
    "DEFERRED_FEE_INCOME": "Deferred fee income",
    "IMPAIRMENT_EXPENSE": "Impairment / provision expense",
    "REFINANCE": "Refinancing clearing (new loan pays off old loan)",
}

JOURNAL_STATUSES = ("PENDING_APPROVAL", "POSTED", "REJECTED", "REVERSED")


class GLAccount(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "gl_accounts"

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name_en: Mapped[str] = mapped_column(String(160), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    account_type: Mapped[str] = mapped_column(String(14), nullable=False)
    parent_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)  # None = any currency
    postable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class AccountMapping(Base, UUIDMixin, TimestampMixin):
    """Posting role -> account, optionally narrowed to a product and/or branch (most specific wins)."""

    __tablename__ = "account_mappings"
    __table_args__ = (UniqueConstraint("key", "product_id", "branch_id", name="uq_account_mapping"),)

    key: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    account_code: Mapped[str] = mapped_column(String(20), nullable=False)
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    branch_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)


class AccountingPeriod(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "accounting_periods"

    code: Mapped[str] = mapped_column(String(7), unique=True, nullable=False)  # YYYY-MM
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(8), default="OPEN", nullable=False)  # OPEN / CLOSED
    closed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reopen_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class JournalEntry(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "journal_entries"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)   # accounting date (open period)
    value_date: Mapped[date] = mapped_column(Date, nullable=False)
    period_code: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    branch_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)  # DISBURSEMENT, REPAYMENT, ACCRUAL, MANUAL, ...
    source_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    manual: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(18), default="POSTED", nullable=False, index=True)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reversal_of_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversed_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)

    lines: Mapped[list["JournalLine"]] = relationship(cascade="all, delete-orphan", order_by="JournalLine.line_no")


class JournalLine(Base, UUIDMixin):
    __tablename__ = "journal_lines"

    journal_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    memo: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
