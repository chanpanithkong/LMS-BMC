"""Phase 6: migration batches, legacy references, append-only triggers (AC-08), trigram search indexes (NFR-PERF-002).

Revision ID: 0003_phase6
Revises: 0002_phase5
"""
from alembic import op
from app.core.database import Base
from app.core.integrity import install_integrity_triggers
from app.core.schema_sync import sync_columns
import app.models  # noqa: F401

revision = "0003_phase6"
down_revision = "0002_phase5"
branch_labels = None
depends_on = None

TRIGRAM = [("borrowers", "name_en"), ("borrowers", "name_km"), ("borrowers", "phone"), ("borrowers", "customer_code"),
           ("loans", "account_no"), ("loan_applications", "reference")]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)  # migration_batches
    sync_columns(bind, Base.metadata)                     # borrowers.legacy_ref, loans.legacy_ref
    op.execute("CREATE INDEX IF NOT EXISTS ix_borrowers_legacy_ref ON borrowers (legacy_ref)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_loans_legacy_ref ON loans (legacy_ref)")
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        for table, col in TRIGRAM:
            op.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_{col}_trgm ON {table} USING gin ({col} gin_trgm_ops)")
    install_integrity_triggers(bind)


def downgrade() -> None:
    # The append-only triggers stay: removing them would weaken AC-08. Drop them by hand only with the auditor's approval.
    for table, col in TRIGRAM:
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_{col}_trgm")
    op.execute("DROP TABLE IF EXISTS migration_batches")
