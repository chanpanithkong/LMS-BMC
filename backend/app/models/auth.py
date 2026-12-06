import uuid
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Optional
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDMixin, utc_now


class Branch(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "branches"

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    # FR-ORG-002: manager, cash points and holiday calendar per branch
    manager_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    cash_points: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    calendar_code: Mapped[str] = mapped_column(String(30), default="KH-DEFAULT", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Role(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    permissions: Mapped[list["RolePermission"]] = relationship(back_populates="role", cascade="all, delete-orphan")


class RolePermission(Base, UUIDMixin):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "module", name="uq_role_module"),)

    role_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False)
    module: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    can_view: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_create: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_update: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_delete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_approve: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_reject: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_process: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_reverse: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_cancel: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_export: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_manage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    scope: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    role: Mapped["Role"] = relationship(back_populates="permissions")


class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(150), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    full_name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    full_name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    phone: Mapped[str] = mapped_column(String(30), nullable=False)
    role_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False)
    branch_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    preferred_lang: Mapped[str] = mapped_column(String(5), default="en", nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mfa_secret: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Employee / HR fields (Module 3.15)
    employee_code: Mapped[Optional[str]] = mapped_column(String(25), unique=True, nullable=True)
    national_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    hire_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    department: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    job_title: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    hourly_cost_usd: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("0.0000"), nullable=False)
    specializations: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)

    # FR-AUTH-006: approval limits per user and currency
    approval_limit_usd: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("0"), nullable=False)
    approval_limit_khr: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"), nullable=False)
    # FR-AUTH-006 (phase 8): limits by action in USD equivalent, e.g. {"WAIVER": "200", "WRITE_OFF": "5000"}; absent = no limit
    action_limits: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=True)
    # FR-AUTH-010: lockout after repeated failures
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # FR-AUTH-007 / BR-SEC-002: a financial role takes effect only after Business Owner approval
    pending_role_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("roles.id", ondelete="SET NULL"), nullable=True)
    pending_role_requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)

    role: Mapped["Role"] = relationship(foreign_keys=[role_id])
    pending_role: Mapped[Optional["Role"]] = relationship(foreign_keys=[pending_role_id])
    branch: Mapped[Optional["Branch"]] = relationship()


class RefreshToken(Base, UUIDMixin):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    family_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class LoginHistory(Base, UUIDMixin):
    __tablename__ = "login_history"

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    username_attempted: Mapped[str] = mapped_column(String(80), nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    failure_reason: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)


class AuditLog(Base, UUIDMixin):
    __tablename__ = "audit_logs"

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    role_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    client_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    endpoint: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    old_values: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    new_values: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
    # FR-AUD-003 / BR-AUD-002: hash chain over the append-only log
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False, index=True)
    prev_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)


class SystemSetting(Base, UUIDMixin, TimestampMixin):
    """Single-row organisation profile & localisation settings (SRS Settings and Administration module)."""

    __tablename__ = "system_settings"

    org_name_en: Mapped[str] = mapped_column(String(150), default="Demonstration Lending Plc.", nullable=False)
    org_name_km: Mapped[str] = mapped_column(String(150), default="ក្រុមហ៊ុនសាកល្បងឥណទាន", nullable=False)
    logo_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    address: Mapped[str] = mapped_column(Text, default="Phnom Penh, Cambodia", nullable=False)
    phone: Mapped[str] = mapped_column(String(50), default="+855 23 000 000", nullable=False)
    email: Mapped[str] = mapped_column(String(120), default="info@example.com", nullable=False)
    vat_tin: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    default_lang: Mapped[str] = mapped_column(String(5), default="en", nullable=False)
    timezone: Mapped[str] = mapped_column(String(40), default="Asia/Phnom_Penh", nullable=False)
    primary_currency: Mapped[str] = mapped_column(String(5), default="USD", nullable=False)
    secondary_currency: Mapped[str] = mapped_column(String(5), default="KHR", nullable=False)
    exchange_rate_khr: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("4050.0000"), nullable=False)
    vat_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("10.00"), nullable=False)
    khr_rounding_step: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    print_template_default: Mapped[str] = mapped_column(String(20), default="A4", nullable=False)
    # Document number prefixes, e.g. {"INV": "INV", "PO": "PO"} — fill from the SRS numbering table.
    number_prefixes: Mapped[dict[str, str]] = mapped_column(JSONType, default=dict, nullable=False)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class DocumentSequence(Base, UUIDMixin):
    __tablename__ = "document_sequences"
    __table_args__ = (UniqueConstraint("doc_type", "year", name="uq_doc_type_year"),)

    doc_type: Mapped[str] = mapped_column(String(20), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    last_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TaxCode(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "tax_codes"

    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    rate_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("10.0000"), nullable=False)
    is_inclusive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Attachment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "attachments"

    entity_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # VEHICLE, INSPECTION, EXPENSE, WORK_ORDER
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), default="application/octet-stream", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(20), default="LOCAL", nullable=False)  # MINIO or LOCAL
    object_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)


class BackgroundJobRun(Base, UUIDMixin):
    __tablename__ = "background_job_runs"

    job_name: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="SUCCESS", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)


class Tenant(Base, UUIDMixin, TimestampMixin):
    """Multi-tenant subscription & quota registry (only used when the SRS requires multi-tenancy)."""

    __tablename__ = "tenants"

    tenant_code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(30), default="ENTERPRISE", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    max_branches: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    max_users: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    contact_email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Notification(Base, UUIDMixin, TimestampMixin):
    """In-app notification centre (bell dropdown + /notifications page)."""

    __tablename__ = "notifications"

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    role_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    severity: Mapped[str] = mapped_column(String(10), default="INFO", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    href: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    entity_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class RateLimitCounter(Base, UUIDMixin):
    """Phase 7: fixed-window request counters shared by every API worker (RATE_LIMIT_BACKEND=database)."""

    __tablename__ = "rate_limit_counters"

    key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
