"""simulateur d'impôt : réglages par année et paie mois par mois

Revision ID: b7c2e9a4d6f1
Revises: d1a7f3c92b54
Create Date: 2026-12-01

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7c2e9a4d6f1"
down_revision: Union[str, None] = "d1a7f3c92b54"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_year_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("year", sa.Integer(), nullable=False, unique=True),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "tax_month_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("person", sa.Integer(), nullable=False),
        sa.Column("net_taxable", sa.Numeric(15, 2), nullable=True),
        sa.Column("rate", sa.Numeric(6, 3), nullable=True),
        sa.Column("withheld_cumul", sa.Numeric(15, 2), nullable=True),
        sa.UniqueConstraint("year", "month", "person", name="uq_tax_month_entry"),
    )
    op.create_index("ix_tax_month_entries_year", "tax_month_entries", ["year"])


def downgrade() -> None:
    op.drop_index("ix_tax_month_entries_year", table_name="tax_month_entries")
    op.drop_table("tax_month_entries")
    op.drop_table("tax_year_settings")
