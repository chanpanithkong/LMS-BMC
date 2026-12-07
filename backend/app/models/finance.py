"""Phase 8 (§6.18, §12): provisioning policy and runs (FR-ACC-008, RPT-38), bank statement reconciliation (FR-ACC-010)
and time-bound approval delegation (FR-AUTH-006).

Provisioning parameters are portfolio-level configuration: versioned, approved by another user and applied prospectively
(§9 configuration table). Rates are the institution's approved methodology (V-09, V-10); the defaults are illustrative.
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

POLICY_TRANSITIONS = {
    "DRAFT": ["PENDING_APPROVAL", "CANCELLED"],
    "PENDING_APPROVAL": ["ACTIVE", "REJECTED", "DRAFT"],
    "ACTIVE": ["SUPERSEDED"],
    "REJECTED": [], "SUPERSEDED": [], "CANCELLED": [],
}
PROVISION_BASES = ("PRINCIPAL", "PRINCIPAL_AND_INTEREST")
# Illustrative classes (to be replaced by the approved policy, V-09)
DEFAULT_CLASSES = [
    {"code": "NORMAL", "label_en": "Normal", "label_km": "ធម្មតា", "min_dpd": 0, "max_dpd": 29, "rate_pct": "1"},
    {"code": "SPECIAL_MENTION", "label_en": "Special mention", "label_km": "ត្រូវតាមដាន", "min_dpd": 30, "max_dpd": 59, "rate_pct": "3"},
    {"code": "SUBSTANDARD", "label_en": "Substandard", "label_km": "ក្រោមស្តង់ដារ", "min_dpd": 60, "max_dpd": 89, "rate_pct": "20"},
    {"code": "DOUBTFUL", "label_en": "Doubtful", "label_km": "សង្ស័យ", "min_dpd": 90, "max_dpd": 179, "rate_pct": "50"},
    {"code": "LOSS", "label_en": "Loss", "label_km": "ខាតបង់", "min_dpd": 180, "max_dpd": None, "rate_pct": "100"},
]

STATEMENT_LINE_STATUSES = ("UNMATCHED", "MATCHED", "ADJUSTMENT_PENDING", "ADJUSTED", "IGNORED")
DELEGATION_ACTIONS = ("LOAN_APPROVAL", "EXCEPTION", "WAIVER", "WRITE_OFF", "REVERSAL", "RESTRUCTURE")


class ProvisionPolicy(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "provision_policies"

    version: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(18), default="DRAFT", nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    base: Mapped[str] = mapped_column(String(24), default="PRINCIPAL", nullable=False)
    classes: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    restructured_min_class: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ProvisionRun(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "provision_runs"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    policy_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("provision_policies.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="POSTED", nullable=False, index=True)  # POSTED / REVERSED
    totals: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)  # per currency and branch
    journal_ids: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    loans: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reversed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reverse_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    lines: Mapped[list["ProvisionLine"]] = relationship(cascade="all, delete-orphan", order_by="ProvisionLine.account_no")


class ProvisionLine(Base, UUIDMixin):
    __tablename__ = "provision_lines"

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("provision_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    account_no: Mapped[str] = mapped_column(String(30), nullable=False)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    dpd: Mapped[int] = mapped_column(Integer, nullable=False)
    class_code: Mapped[str] = mapped_column(String(30), nullable=False)
    restructured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    base_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    rate_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    required: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)


class BankStatement(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "bank_statements"

    number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    account_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    statement_ref: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    period_from: Mapped[date] = mapped_column(Date, nullable=False)
    period_to: Mapped[date] = mapped_column(Date, nullable=False)
    opening_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    closing_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="OPEN", nullable=False, index=True)  # OPEN / RECONCILED
    file_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    reconciled_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reconciled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)

    lines: Mapped[list["BankStatementLine"]] = relationship(cascade="all, delete-orphan", order_by="BankStatementLine.line_no")


class BankStatementLine(Base, UUIDMixin):
    __tablename__ = "bank_statement_lines"
    __table_args__ = (UniqueConstraint("statement_id", "line_no", name="uq_bank_line"),)

    statement_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("bank_statements.id", ondelete="CASCADE"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)  # + money in, - money out
    status: Mapped[str] = mapped_column(String(20), default="UNMATCHED", nullable=False)
    match_method: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # AUTO / MANUAL
    adjustment_journal_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    matched_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    matched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class BankMatch(Base, UUIDMixin):
    """A general-ledger line on the bank account cleared by one statement line (a GL line clears once)."""

    __tablename__ = "bank_matches"

    statement_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("bank_statement_lines.id", ondelete="CASCADE"),
                                                         nullable=False, index=True)
    journal_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), unique=True, nullable=False)


class ApprovalDelegation(Base, UUIDMixin, TimestampMixin):
    """FR-AUTH-006: an approver's limits lent to another user for a period (the delegate keeps their own permissions)."""

    __tablename__ = "approval_delegations"

    from_user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    to_user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    actions: Mapped[list[Any]] = mapped_column(JSONType, default=list, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE", nullable=False, index=True)  # ACTIVE / REVOKED
    revoked_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# ----------------------------------------------------------------------------- variable rates (phase 9, FR-CALC-013)
RATE_VALUE_TRANSITIONS = {"PENDING_APPROVAL": ["APPROVED", "REJECTED"], "APPROVED": ["APPLIED"], "REJECTED": [], "APPLIED": []}


class RateIndex(Base, UUIDMixin, TimestampMixin):
    """A reference rate named by variable-rate product versions (product.rate_index = code)."""

    __tablename__ = "rate_indexes"

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name_en: Mapped[str] = mapped_column(String(160), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)  # None = any currency
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    values: Mapped[list["RateIndexValue"]] = relationship(back_populates="index", cascade="all, delete-orphan",
                                                          order_by="RateIndexValue.effective_from.desc()")


class RateIndexValue(Base, UUIDMixin, TimestampMixin):
    """An index value from an effective date. Maker-checker; once approved it reprices the variable-rate loans on that index
    from its effective date (new schedule version for the remaining installments)."""

    __tablename__ = "rate_index_values"
    __table_args__ = (UniqueConstraint("index_id", "effective_from", name="uq_rate_index_value_date"),)

    index_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("rate_indexes.id", ondelete="CASCADE"), nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    value_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(18), default="PENDING_APPROVAL", nullable=False, index=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_summary: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    index: Mapped[RateIndex] = relationship(back_populates="values")
