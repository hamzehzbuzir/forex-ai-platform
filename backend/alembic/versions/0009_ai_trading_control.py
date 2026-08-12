"""add durable AI trading control

Revision ID: 0009_ai_trading_control
Revises: 0008_mt5_risk_limits
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_ai_trading_control"
down_revision: str | None = "0008_mt5_risk_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mt5_accounts",
        sa.Column(
            "ai_trading_enabled",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("mt5_accounts", "ai_trading_enabled")
