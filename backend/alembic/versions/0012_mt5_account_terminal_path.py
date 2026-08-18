"""add mt5_accounts.terminal_path for multi-account terminal isolation

Revision ID: 0012_mt5_account_terminal_path
Revises: 0011_notifications
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_mt5_account_terminal_path"
down_revision: str | None = "0011_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mt5_accounts",
        sa.Column("terminal_path", sa.String(length=500), nullable=True),
    )
    op.create_unique_constraint(
        "uq_mt5_accounts_terminal_path",
        "mt5_accounts",
        ["terminal_path"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_mt5_accounts_terminal_path",
        "mt5_accounts",
        type_="unique",
    )
    op.drop_column("mt5_accounts", "terminal_path")
