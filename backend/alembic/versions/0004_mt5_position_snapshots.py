"""add MT5 position snapshots

Revision ID: 0004_mt5_position_snapshots
Revises: 0003_mt5_account_snapshot
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0004_mt5_position_snapshots"
down_revision: Union[str, None] = "0003_mt5_account_snapshot"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    op.create_table(
        "mt5_position_snapshots",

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
            "ticket",
            sa.BigInteger(),
            nullable=False,
        ),

        sa.Column(
            "identifier",
            sa.BigInteger(),
            nullable=True,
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
            nullable=False,
        ),

        sa.Column(
            "side",
            sa.String(length=8),
            nullable=False,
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
            "entry_price",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "current_price",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=False,
        ),

        sa.Column(
            "stop_loss",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=True,
        ),

        sa.Column(
            "take_profit",
            sa.Numeric(
                precision=24,
                scale=8,
            ),
            nullable=True,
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
            "swap",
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
            "opened_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.Column(
            "broker_updated_at",
            sa.DateTime(timezone=True),
            nullable=True,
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
            "ticket",
            name=(
                "uq_mt5_position_snapshots_"
                "account_ticket"
            ),
        ),
    )

    op.create_index(
        "ix_mt5_position_snapshots_user_id",
        "mt5_position_snapshots",
        ["user_id"],
        unique=False,
    )

    op.create_index(
        "ix_mt5_position_snapshots_account_id",
        "mt5_position_snapshots",
        ["account_id"],
        unique=False,
    )


def downgrade() -> None:

    op.drop_index(
        "ix_mt5_position_snapshots_account_id",
        table_name="mt5_position_snapshots",
    )

    op.drop_index(
        "ix_mt5_position_snapshots_user_id",
        table_name="mt5_position_snapshots",
    )

    op.drop_table(
        "mt5_position_snapshots"
    )
