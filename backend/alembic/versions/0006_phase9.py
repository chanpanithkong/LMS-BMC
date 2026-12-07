"""Phase 9: variable-rate indexes, tranche disbursement, refinancing, capitalisation.

Revision ID: 0006_phase9
Revises: 0005_phase8
"""
from alembic import op
from app.core.database import Base
from app.core.schema_sync import sync_columns
import app.models  # noqa: F401

revision = "0006_phase9"
down_revision = "0005_phase8"
branch_labels = None
depends_on = None

NEW_TABLES = ["rate_indexes", "rate_index_values"]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)  # rate_indexes, rate_index_values
    sync_columns(bind, Base.metadata)  # loan_product_versions.disbursement, loan_applications.refinances_loan_id,
    #                                    disbursements.refinance_loan_id / payoff_amount


def downgrade() -> None:
    for t in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
