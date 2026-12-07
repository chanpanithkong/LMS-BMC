"""Phase 3 origination: APP (§6.6), CRA (§6.7), AGR (§6.8) and the loan record created at approval.

Money is Numeric/Decimal throughout. Submitted application terms are frozen in ApplicationVersion (BR-APP-001);
recommendations and decisions are separate records (BR-CRA-002); executed agreements are never replaced (BR-DOC-002).
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin

# §6.6 "Statuses and transitions" (BR-APP-003). EXPIRED is set by the expiry job only.
APPLICATION_TRANSITIONS = {
    "DRAFT": ["SUBMITTED", "WITHDRAWN"],
    "SUBMITTED": ["UNDER_REVIEW", "WITHDRAWN"],
    "UNDER_REVIEW": ["PENDING_DOCUMENTS", "PENDING_CREDIT_ASSESSMENT", "WITHDRAWN"],
    "PENDING_DOCUMENTS": ["UNDER_REVIEW", "WITHDRAWN", "EXPIRED"],
    # CRA A1: the analyst may send the file back for more information.
    "PENDING_CREDIT_ASSESSMENT": ["PENDING_APPROVAL", "PENDING_DOCUMENTS", "WITHDRAWN"],
    "PENDING_APPROVAL": ["APPROVED", "REJECTED", "PENDING_APPROVAL", "WITHDRAWN"],
    "APPROVED": ["EXPIRED"],
    "REJECTED": ["DRAFT"],
    "WITHDRAWN": [],
    "EXPIRED": [],
}
APPLICATION_STATUSES = tuple(APPLICATION_TRANSITIONS)
OPEN_APPLICATION_STATUSES = ("DRAFT", "SUBMITTED", "UNDER_REVIEW", "PENDING_DOCUMENTS", "PENDING_CREDIT_ASSESSMENT", "PENDING_APPROVAL")

# §6.13 loan statuses; phase 4 adds disbursement (ACTIVE); closure and write-off arrive with phase 5.
LOAN_TRANSITIONS = {
    "PENDING_ACCEPTANCE": ["ACCEPTED", "CANCELLED"],
    "ACCEPTED": ["PENDING_DISBURSEMENT", "CANCELLED"],
    "PENDING_DISBURSEMENT": ["ACTIVE", "CANCELLED"],
    # ACTIVE -> PENDING_DISBURSEMENT only through an approved disbursement reversal (FR-DISB-010).
    "ACTIVE": ["CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "WRITTEN_OFF", "PENDING_DISBURSEMENT"],
    # FR-CLS-008: a closed loan reopens only through an approved correction (reversal of the final payment).
    "CLOSED_PAID": ["ACTIVE"], "CLOSED_EARLY_SETTLEMENT": ["ACTIVE"], "WRITTEN_OFF": [], "CANCELLED": [],
}
CLOSED_LOAN_STATUSES = ("CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "CANCELLED")

# FR-AGR-001 document types. Phase 3 generates the origination documents; the rest arrive with their modules.
DOCUMENT_TYPES = ("LOAN_AGREEMENT", "REPAYMENT_SCHEDULE", "DISBURSEMENT_AUTHORISATION", "BORROWER_ACKNOWLEDGEMENT",
                  "COLLATERAL_RECEIPT", "GUARANTOR_AGREEMENT", "PAYMENT_RECEIPT", "LOAN_STATEMENT",
                  "RESTRUCTURING_AGREEMENT", "CLOSURE_CONFIRMATION")
GENERATED_TYPES = DOCUMENT_TYPES[:6]


class LoanApplication(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "loan_applications"

    reference: Mapped[Optional[str]] = mapped_column(String(30), unique=True, nullable=True, index=True)  # FR-APP-006
    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id"), nullable=False, index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_products.id"), nullable=False)
    product_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_product_versions.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False, index=True)
    status_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # submitted versions so far

    # Requested terms (FR-APP-001)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    term: Mapped[int] = mapped_column(Integer, nullable=False)
    frequency: Mapped[str] = mapped_column(String(12), nullable=False)
    amortisation: Mapped[str] = mapped_column(String(20), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)  # in product rate unit
    grace_type: Mapped[str] = mapped_column(String(20), default="NONE", nullable=False)
    grace_periods: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    expected_disbursement_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Phase 9 (FR-RST-009): this loan's disbursement pays off the named loan of the same borrower.
    refinances_loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    first_due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # FR-APP-002 (in application currency, monthly)
    monthly_income: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    monthly_expenses: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    existing_installments: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    income_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    expense_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    debt_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)

    # FR-APP-004 waivers [{code, reason, waived_by, waived_at}]
    document_waivers: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    # FR-APP-005 last preliminary affordability (informational)
    preliminary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)

    # Approval routing (FR-CRA-007/008)
    approval_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # decisions recorded in this round
    required_role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # from product approval matrix
    approved_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    approved_term: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    approved_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    loan_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)

    last_activity_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    versions: Mapped[list["ApplicationVersion"]] = relationship(cascade="all, delete-orphan", order_by="ApplicationVersion.version_no")
    history: Mapped[list["ApplicationStatusHistory"]] = relationship(cascade="all, delete-orphan", order_by="ApplicationStatusHistory.created_at")
    comments: Mapped[list["ApplicationComment"]] = relationship(cascade="all, delete-orphan", order_by="ApplicationComment.created_at")
    assessments: Mapped[list["CreditAssessment"]] = relationship(cascade="all, delete-orphan", order_by="CreditAssessment.version_no")
    decisions: Mapped[list["ApprovalDecision"]] = relationship(cascade="all, delete-orphan", order_by="ApprovalDecision.created_at")
    conditions: Mapped[list["ApplicationCondition"]] = relationship(cascade="all, delete-orphan", order_by="ApplicationCondition.created_at")
    exceptions: Mapped[list["PolicyException"]] = relationship(cascade="all, delete-orphan", order_by="PolicyException.created_at")


class ApplicationVersion(Base, UUIDMixin, TimestampMixin):
    """BR-APP-001: immutable snapshot of what was submitted."""

    __tablename__ = "application_versions"
    __table_args__ = (UniqueConstraint("application_id", "version_no", name="uq_application_version"),)

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)


class ApplicationStatusHistory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "application_status_history"

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    version_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ApplicationComment(Base, UUIDMixin, TimestampMixin):
    """FR-APP-009: comments by stage; CREDIT comments are visible to credit staff only."""

    __tablename__ = "application_comments"

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String(30), nullable=False)
    visibility: Mapped[str] = mapped_column(String(10), default="ALL", nullable=False)  # ALL / CREDIT
    body: Mapped[str] = mapped_column(Text, nullable=False)


class CreditAssessment(Base, UUIDMixin, TimestampMixin):
    """FR-CRA-001..006: versioned analyst assessment and recommendation (separate from decisions)."""

    __tablename__ = "credit_assessments"
    __table_args__ = (UniqueConstraint("application_id", "version_no", name="uq_assessment_version"),)

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    application_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="DRAFT", nullable=False)  # DRAFT / SUBMITTED
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    monthly_income: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    monthly_expenses: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    existing_installments: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    proposed_installment: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    net_disposable_income: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    dsr_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 2), nullable=True)
    capacity_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 2), nullable=True)
    evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rule_version: Mapped[str] = mapped_column(String(60), nullable=False)
    rule_results: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    checklist: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    risk_grade: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    suggested_grade: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    recommendation: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # APPROVE / APPROVE_WITH_CONDITIONS / REJECT
    recommended_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    proposed_conditions: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    submitted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprovalDecision(Base, UUIDMixin, TimestampMixin):
    """FR-CRA-012 decision record."""

    __tablename__ = "approval_decisions"

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    level_no: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)  # APPROVE / CONDITIONAL_APPROVE / REJECT / ESCALATE
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)  # APPROVED / REJECTED / ESCALATED
    role_code: Mapped[str] = mapped_column(String(20), nullable=False)
    approver_limit: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    term: Mapped[int] = mapped_column(Integer, nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    conditions: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    previous_status: Mapped[str] = mapped_column(String(30), nullable=False)
    application_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    assessment_version_no: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class ApplicationCondition(Base, UUIDMixin, TimestampMixin):
    """FR-CRA-009: conditions with stage and fulfilment."""

    __tablename__ = "application_conditions"

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)  # PRE_DISBURSEMENT / POST_DISBURSEMENT
    status: Mapped[str] = mapped_column(String(10), default="OPEN", nullable=False)  # OPEN / FULFILLED / WAIVED
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fulfilled_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fulfilled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PolicyException(Base, UUIDMixin, TimestampMixin):
    """BR-CRA-003 / FR-CRA-010: any deviation from product policy needs exception approval."""

    __tablename__ = "policy_exceptions"

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    message_km: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="PENDING", nullable=False)  # PENDING / APPROVED / REJECTED
    justification: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Loan(Base, UUIDMixin, TimestampMixin):
    """Created when an application is finally approved (status Pending Acceptance)."""

    __tablename__ = "loans"

    account_no: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    legacy_ref: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)  # §20.7 legacy number
    application_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_applications.id"), nullable=False, unique=True)
    borrower_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("borrowers.id"), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id"), nullable=False, index=True)
    product_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loan_product_versions.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING_ACCEPTANCE", nullable=False, index=True)
    status_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    principal: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    term: Mapped[int] = mapped_column(Integer, nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    rate_unit: Mapped[str] = mapped_column(String(8), nullable=False)
    interest_method: Mapped[str] = mapped_column(String(10), nullable=False)
    amortisation: Mapped[str] = mapped_column(String(20), nullable=False)
    frequency: Mapped[str] = mapped_column(String(12), nullable=False)
    day_count: Mapped[str] = mapped_column(String(8), nullable=False)
    disbursement_date: Mapped[date] = mapped_column(Date, nullable=False)
    first_due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    terms_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    terms_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    schedule: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)  # proposed schedule (anchored at disbursement)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)

    documents: Mapped[list["GeneratedDocument"]] = relationship(cascade="all, delete-orphan", order_by="GeneratedDocument.created_at.desc()")
    status_history: Mapped[list["LoanStatusHistory"]] = relationship(cascade="all, delete-orphan", order_by="LoanStatusHistory.created_at")


class LoanStatusHistory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "loan_status_history"

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class DocumentTemplate(Base, UUIDMixin, TimestampMixin):
    """FR-AGR-002: versioned bilingual templates; a version is used only after a second user approves it."""

    __tablename__ = "document_templates"
    __table_args__ = (UniqueConstraint("doc_type", "language", "version_no", name="uq_template_version"),)

    doc_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(10), nullable=False)  # EN / KM / BILINGUAL
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title_en: Mapped[str] = mapped_column(String(160), nullable=False)
    title_km: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    body_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    body_km: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(18), default="DRAFT", nullable=False)  # DRAFT / PENDING_APPROVAL / APPROVED / REJECTED / RETIRED
    submitted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class GeneratedDocument(Base, UUIDMixin, TimestampMixin):
    """FR-AGR-004: generated PDF with template version, data snapshot and hash; executed copy locked."""

    __tablename__ = "generated_documents"
    __table_args__ = (UniqueConstraint("loan_id", "doc_type", "language", "version_no", name="uq_generated_version"),)

    loan_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("loans.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    template_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("document_templates.id"), nullable=False)
    template_version: Mapped[int] = mapped_column(Integer, nullable=False)
    terms_version: Mapped[int] = mapped_column(Integer, nullable=False)
    data_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="GENERATED", nullable=False)  # GENERATED / SUPERSEDED / EXECUTED
    # FR-AGR-005 signing
    executed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    signing_method: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)  # WET / ELECTRONIC
    signed_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    signatories: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    executed_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    executed_object_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    executed_storage_backend: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    executed_file_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    executed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    executed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
