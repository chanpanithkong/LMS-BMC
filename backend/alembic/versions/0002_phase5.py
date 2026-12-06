"""Phase 5: collections, charges, settlement, refunds, modifications, communications;
loan_installments.carried_interest.

Revision ID: 0002_phase5
Revises: 0001_baseline
"""
from alembic import op
from app.core.database import Base
from app.core.schema_sync import sync_columns
import app.models  # noqa: F401

revision = "0002_phase5"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)  # new phase 5 tables
    sync_columns(bind, Base.metadata)                     # new columns on existing tables


def downgrade() -> None:
    bind = op.get_bind()
    for name in ("communications", "borrower_consents", "message_templates", "loan_modifications", "refunds",
                 "settlement_quotes", "charge_waivers", "penalty_charges", "promises_to_pay", "collection_contacts",
                 "collection_cases"):
        op.execute(f"DROP TABLE IF EXISTS {name}")
