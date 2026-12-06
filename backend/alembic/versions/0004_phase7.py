"""Phase 7: write-offs, rate-limit counters, document disposal, pawn lending, payment gateway, borrower portal.

Revision ID: 0004_phase7
Revises: 0003_phase6
"""
from alembic import op
from app.core.database import Base
from app.core.schema_sync import sync_columns
import app.models  # noqa: F401

revision = "0004_phase7"
down_revision = "0003_phase6"
branch_labels = None
depends_on = None

NEW_TABLES = ["write_offs", "rate_limit_counters", "pawn_inspections", "pawn_tickets", "pawn_disposals", "pawn_incidents",
              "pawn_vault_counts", "payment_providers", "gateway_payments", "gateway_settlements", "portal_accounts", "portal_otps"]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)  # the new tables above
    sync_columns(bind, Base.metadata)                     # loan_balances.written_off, documents.disposed_*


def downgrade() -> None:
    for t in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
