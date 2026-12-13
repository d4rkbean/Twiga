"""dépenses à venir : débit prévu et prévisions

Revision ID: c5a9e1f7b302
Revises: b7c2e9a4d6f1
Create Date: 2026-12-13

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5a9e1f7b302"
down_revision: Union[str, None] = "b7c2e9a4d6f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("pending_checks", sa.Column("planned_date", sa.Date(), nullable=True))
    op.add_column(
        "pending_checks", sa.Column("is_forecast", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.alter_column("pending_checks", "account_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # Les prévisions n'existent pas dans l'ancien schéma.
    op.execute("DELETE FROM pending_checks WHERE is_forecast OR account_id IS NULL")
    op.alter_column("pending_checks", "account_id", existing_type=sa.Integer(), nullable=False)
    op.drop_column("pending_checks", "is_forecast")
    op.drop_column("pending_checks", "planned_date")
