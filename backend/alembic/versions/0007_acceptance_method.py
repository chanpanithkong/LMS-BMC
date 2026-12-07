"""Widen loan_modifications.acceptance_method to 20 characters ("WET_SIGNATURE" is 13; PostgreSQL rejected it).

Revision ID: 0007_acceptance_method
Revises: 0006_phase9
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_acceptance_method"
down_revision = "0006_phase9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":  # SQLite does not enforce VARCHAR lengths
        op.alter_column("loan_modifications", "acceptance_method", type_=sa.String(20), existing_nullable=True)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column("loan_modifications", "acceptance_method", type_=sa.String(12), existing_nullable=True)
