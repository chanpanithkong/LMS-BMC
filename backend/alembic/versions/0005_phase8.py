"""Phase 8: provisioning, accrual suspension and fee recognition, bank reconciliation, approval delegation.

Revision ID: 0005_phase8
Revises: 0004_phase7
"""
from alembic import op
from app.core.database import Base
from app.core.schema_sync import sync_columns
import app.models  # noqa: F401

revision = "0005_phase8"
down_revision = "0004_phase7"
branch_labels = None
depends_on = None

NEW_TABLES = ["provision_policies", "provision_runs", "provision_lines", "bank_statements", "bank_statement_lines",
              "bank_matches", "approval_delegations"]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)  # the new tables above
    sync_columns(bind, Base.metadata)                     # loan_balances.accrual_suspended, users.action_limits


def downgrade() -> None:
    for t in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
