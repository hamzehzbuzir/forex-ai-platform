"""add MT5 account snapshot fields

Revision ID: 0003_mt5_account_snapshot
Revises: 0002_token_version
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0003_mt5_account_snapshot"
down_revision: Union[str, None] = "0002_token_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "broker_company",
            sa.String(length=200),
            nullable=True,
        ),
    )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "currency",
            sa.String(length=32),
            nullable=True,
        ),
    )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "leverage",
            sa.Integer(),
            nullable=True,
        ),
    )

    for name in (
        "balance",
        "equity",
        "profit",
        "margin",
        "margin_free",
        "margin_level",
    ):
        op.add_column(
            "mt5_accounts",
            sa.Column(
                name,
                sa.Numeric(
                    precision=24,
                    scale=8,
                ),
                nullable=True,
            ),
        )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "trade_allowed",
            sa.Boolean(),
            nullable=True,
        ),
    )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "trade_expert",
            sa.Boolean(),
            nullable=True,
        ),
    )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "positions_count",
            sa.Integer(),
            nullable=True,
        ),
    )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "orders_count",
            sa.Integer(),
            nullable=True,
        ),
    )

    op.add_column(
        "mt5_accounts",
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:

    op.drop_column(
        "mt5_accounts",
        "last_synced_at",
    )

    op.drop_column(
        "mt5_accounts",
        "orders_count",
    )

    op.drop_column(
        "mt5_accounts",
        "positions_count",
    )

    op.drop_column(
        "mt5_accounts",
        "trade_expert",
    )

    op.drop_column(
        "mt5_accounts",
        "trade_allowed",
    )

    op.drop_column(
        "mt5_accounts",
        "margin_level",
    )

    op.drop_column(
        "mt5_accounts",
        "margin_free",
    )

    op.drop_column(
        "mt5_accounts",
        "margin",
    )

    op.drop_column(
        "mt5_accounts",
        "profit",
    )

    op.drop_column(
        "mt5_accounts",
        "equity",
    )

    op.drop_column(
        "mt5_accounts",
        "balance",
    )

    op.drop_column(
        "mt5_accounts",
        "leverage",
    )

    op.drop_column(
        "mt5_accounts",
        "currency",
    )

    op.drop_column(
        "mt5_accounts",
        "broker_company",
    )
