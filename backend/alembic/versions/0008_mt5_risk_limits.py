"""add durable MT5 risk limits

Revision ID: 0008_mt5_risk_limits
Revises: 0007_ai_model_versions
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_mt5_risk_limits"
down_revision: str | None = "0007_ai_model_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mt5_accounts",
        sa.Column(
            "risk_per_trade_percent",
            sa.Numeric(precision=5, scale=2),
            server_default=sa.text("0.25"),
            nullable=False,
        ),
    )
    op.add_column(
        "mt5_accounts",
        sa.Column(
            "maximum_daily_loss_percent",
            sa.Numeric(precision=5, scale=2),
            server_default=sa.text("2.00"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_mt5_accounts_risk_per_trade_percent",
        "mt5_accounts",
        "risk_per_trade_percent >= 0.25 AND risk_per_trade_percent <= 1.00",
    )
    op.create_check_constraint(
        "ck_mt5_accounts_maximum_daily_loss_percent",
        "mt5_accounts",
        (
            "maximum_daily_loss_percent >= 1.00 "
            "AND maximum_daily_loss_percent <= 10.00"
        ),
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_mt5_accounts_maximum_daily_loss_percent",
        "mt5_accounts",
        type_="check",
    )
    op.drop_constraint(
        "ck_mt5_accounts_risk_per_trade_percent",
        "mt5_accounts",
        type_="check",
    )
    op.drop_column("mt5_accounts", "maximum_daily_loss_percent")
    op.drop_column("mt5_accounts", "risk_per_trade_percent")
