"""FIL module: document categories, documents, versions, access log (LMS-SRS-001 §6.21)."""
import uuid
from datetime import date
from typing import Optional

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin

CLASSIFICATIONS = ("INTERNAL", "CONFIDENTIAL", "RESTRICTED")


class DocumentCategory(Base, UUIDMixin, TimestampMixin):
    """FR-FIL-001. RESTRICTED categories (identity documents) need full-identification permission."""

    __tablename__ = "document_categories"

    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_km: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    classification: Mapped[str] = mapped_column(String(14), default="CONFIDENTIAL", nullable=False)
    retention_years: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Document(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "documents"

    entity_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)  # BORROWER, ...
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("branches.id"), nullable=False, index=True)
    category_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("document_categories.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    retention_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    legal_hold: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # FR-FIL-006 retention disposal (phase 7): the files are destroyed; this record, hashes and the audit trail remain
    disposed_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    disposed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    disposal_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    category: Mapped[DocumentCategory] = relationship()
    versions: Mapped[list["DocumentVersion"]] = relationship(cascade="all, delete-orphan", order_by="DocumentVersion.version_no.desc()")


class DocumentVersion(Base, UUIDMixin, TimestampMixin):
    """FR-FIL-002: every upload is a new version; earlier versions stay."""

    __tablename__ = "document_versions"

    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(60), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class DocumentAccessLog(Base, UUIDMixin, TimestampMixin):
    """FR-FIL-005: views and downloads of documents."""

    __tablename__ = "document_access_logs"

    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(12), nullable=False)  # UPLOAD / LINK / DOWNLOAD
    client_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
