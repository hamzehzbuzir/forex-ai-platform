"""add maximum open trades

Revision ID: b8b40b3e295a
Revises: 0006_ai_learning_foundation
Create Date: 2026-08-11 08:40:23.812283
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'b8b40b3e295a'
down_revision: str | None = '0006_ai_learning_foundation'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mt5_accounts",
        sa.Column(
            "maximum_open_trades",
            sa.Integer(),
            server_default=sa.text("10"),
            nullable=False,
        ),
    )

    op.create_check_constraint(
        "ck_mt5_accounts_maximum_open_trades",
        "mt5_accounts",
        (
            "maximum_open_trades >= 1 "
            "AND maximum_open_trades <= 10"
        ),
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_mt5_accounts_maximum_open_trades",
        "mt5_accounts",
        type_="check",
    )

    op.drop_column(
        "mt5_accounts",
        "maximum_open_trades",
    )
