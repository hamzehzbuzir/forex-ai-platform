"""add MT5 deal history

Revision ID: 0005_mt5_deals
Revises: 0004_mt5_position_snapshots
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0005_mt5_deals"
down_revision: Union[str, None] = (
    "0004_mt5_position_snapshots"
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    op.create_table(
        "mt5_deals",

        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),

        sa.Column(
            "user_id",
            sa.Uuid(),
            nullable=False,
        ),

        sa.Column(
            "account_id",
            sa.Uuid(),
            nullable=False,
        ),

        sa.Column(
            "deal_ticket",
            sa.BigInteger(),
            nullable=False,
        ),

        sa.Column(
            "order_ticket",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "position_id",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "time_msc",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "deal_type",
            sa.Integer(),
            nullable=False,
        ),

        sa.Column(
            "entry_type",
            sa.Integer(),
            nullable=False,
        ),

        sa.Column(
            "magic",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "reason",
            sa.Integer(),
            nullable=True,
        ),

        sa.Column(
            "symbol",
            sa.String(length=64),
            nullable=True,
        ),

        sa.Column(
            "volume",
            sa.Numeric(
                precision=16,
                scale=4,
            ),
            nullable=False,
        ),

        sa.Column(
            "price",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "commission",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "swap",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "profit",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "fee",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "comment",
            sa.String(length=255),
            nullable=True,
        ),

        sa.Column(
            "external_id",
            sa.String(length=255),
            nullable=True,
        ),

        sa.Column(
            "executed_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),

        sa.ForeignKeyConstraint(
            ["account_id"],
            ["mt5_accounts.id"],
            ondelete="CASCADE",
        ),

        sa.PrimaryKeyConstraint(
            "id",
        ),

        sa.UniqueConstraint(
            "account_id",
            "deal_ticket",
            name="uq_mt5_deals_account_ticket",
        ),
    )

    op.create_index(
        "ix_mt5_deals_user_id",
        "mt5_deals",
        ["user_id"],
        unique=False,
    )

    op.create_index(
        "ix_mt5_deals_account_id",
        "mt5_deals",
        ["account_id"],
        unique=False,
    )

    op.create_index(
        "ix_mt5_deals_account_executed_at",
        "mt5_deals",
        [
            "account_id",
            "executed_at",
        ],
        unique=False,
    )

    op.create_index(
        "ix_mt5_deals_account_position",
        "mt5_deals",
        [
            "account_id",
            "position_id",
        ],
        unique=False,
    )


def downgrade() -> None:

    op.drop_index(
        "ix_mt5_deals_account_position",
        table_name="mt5_deals",
    )

    op.drop_index(
        "ix_mt5_deals_account_executed_at",
        table_name="mt5_deals",
    )

    op.drop_index(
        "ix_mt5_deals_account_id",
        table_name="mt5_deals",
    )

    op.drop_index(
        "ix_mt5_deals_user_id",
        table_name="mt5_deals",
    )

    op.drop_table(
        "mt5_deals"
    )
