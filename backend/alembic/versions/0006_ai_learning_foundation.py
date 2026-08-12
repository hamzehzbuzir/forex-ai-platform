"""add AI learning foundation

Revision ID: 0006_ai_learning_foundation
Revises: 0005_mt5_deals
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0006_ai_learning_foundation"

down_revision: Union[str, None] = (
    "0005_mt5_deals"
)

branch_labels: Union[
    str,
    Sequence[str],
    None,
] = None

depends_on: Union[
    str,
    Sequence[str],
    None,
] = None


def upgrade() -> None:

    op.create_table(
        "ai_trade_decisions",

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
            "symbol",
            sa.String(length=64),
            nullable=False,
        ),

        sa.Column(
            "timeframe",
            sa.String(length=16),
            nullable=False,
        ),

        sa.Column(
            "strategy",
            sa.String(length=128),
            nullable=False,
        ),

        sa.Column(
            "session",
            sa.String(length=64),
            nullable=True,
        ),

        sa.Column(
            "market_regime",
            sa.String(length=64),
            nullable=True,
        ),

        sa.Column(
            "direction",
            sa.String(length=16),
            nullable=False,
        ),

        sa.Column(
            "strategy_raw_score",
            sa.Numeric(10, 8),
            nullable=True,
        ),

        sa.Column(
            "model_confidence",
            sa.Numeric(10, 8),
            nullable=True,
        ),

        sa.Column(
            "final_confidence",
            sa.Numeric(10, 8),
            nullable=True,
        ),

        sa.Column(
            "confidence_type",
            sa.String(length=64),
            nullable=True,
        ),

        sa.Column(
            "model_version",
            sa.String(length=128),
            nullable=True,
        ),

        sa.Column(
            "entry_price",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "stop_loss",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "take_profit",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "risk_reward",
            sa.Numeric(12, 6),
            nullable=True,
        ),

        sa.Column(
            "spread_price",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "spread_points",
            sa.Numeric(16, 4),
            nullable=True,
        ),

        sa.Column(
            "risk_percent",
            sa.Numeric(10, 6),
            nullable=True,
        ),

        sa.Column(
            "risk_amount",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "lot_size",
            sa.Numeric(16, 4),
            nullable=True,
        ),

        sa.Column(
            "feature_snapshot",
            sa.JSON(),
            nullable=True,
        ),

        sa.Column(
            "risk_snapshot",
            sa.JSON(),
            nullable=True,
        ),

        sa.Column(
            "setup_reason",
            sa.Text(),
            nullable=True,
        ),

        sa.Column(
            "mt5_order_ticket",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "mt5_position_ticket",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
        ),

        sa.Column(
            "decision_at",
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
    )


    op.create_index(
        "ix_ai_trade_decisions_user_id",
        "ai_trade_decisions",
        ["user_id"],
        unique=False,
    )

    op.create_index(
        "ix_ai_trade_decisions_account_id",
        "ai_trade_decisions",
        ["account_id"],
        unique=False,
    )

    op.create_index(
        "ix_ai_trade_decisions_account_created",
        "ai_trade_decisions",
        [
            "account_id",
            "created_at",
        ],
        unique=False,
    )

    op.create_index(
        "ix_ai_trade_decisions_account_status",
        "ai_trade_decisions",
        [
            "account_id",
            "status",
        ],
        unique=False,
    )

    op.create_index(
        "ix_ai_trade_decisions_strategy",
        "ai_trade_decisions",
        [
            "strategy",
            "symbol",
            "timeframe",
        ],
        unique=False,
    )


    op.create_table(
        "ai_learning_samples",

        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),

        sa.Column(
            "decision_id",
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
            "mt5_position_ticket",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "result",
            sa.String(length=16),
            nullable=False,
        ),

        sa.Column(
            "exit_price",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "gross_profit",
            sa.Numeric(24, 8),
            nullable=False,
        ),

        sa.Column(
            "commission",
            sa.Numeric(24, 8),
            nullable=False,
        ),

        sa.Column(
            "swap",
            sa.Numeric(24, 8),
            nullable=False,
        ),

        sa.Column(
            "fee",
            sa.Numeric(24, 8),
            nullable=False,
        ),

        sa.Column(
            "net_profit",
            sa.Numeric(24, 8),
            nullable=False,
        ),

        sa.Column(
            "holding_seconds",
            sa.BigInteger(),
            nullable=True,
        ),

        sa.Column(
            "mae",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "mfe",
            sa.Numeric(24, 8),
            nullable=True,
        ),

        sa.Column(
            "exit_reason",
            sa.String(length=128),
            nullable=True,
        ),

        sa.Column(
            "why_win",
            sa.Text(),
            nullable=True,
        ),

        sa.Column(
            "why_loss",
            sa.Text(),
            nullable=True,
        ),

        sa.Column(
            "post_trade_analysis",
            sa.JSON(),
            nullable=True,
        ),

        sa.Column(
            "learning_status",
            sa.String(length=32),
            nullable=False,
        ),

        sa.Column(
            "closed_at",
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
            ["decision_id"],
            ["ai_trade_decisions.id"],
            ondelete="CASCADE",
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
            "decision_id",
            name="uq_ai_learning_samples_decision",
        ),
    )


    op.create_index(
        "ix_ai_learning_samples_decision_id",
        "ai_learning_samples",
        ["decision_id"],
        unique=False,
    )

    op.create_index(
        "ix_ai_learning_samples_user_id",
        "ai_learning_samples",
        ["user_id"],
        unique=False,
    )

    op.create_index(
        "ix_ai_learning_samples_account_id",
        "ai_learning_samples",
        ["account_id"],
        unique=False,
    )

    op.create_index(
        "ix_ai_learning_samples_account_closed",
        "ai_learning_samples",
        [
            "account_id",
            "closed_at",
        ],
        unique=False,
    )

    op.create_index(
        "ix_ai_learning_samples_result",
        "ai_learning_samples",
        [
            "result",
            "learning_status",
        ],
        unique=False,
    )


def downgrade() -> None:

    op.drop_index(
        "ix_ai_learning_samples_result",
        table_name="ai_learning_samples",
    )

    op.drop_index(
        "ix_ai_learning_samples_account_closed",
        table_name="ai_learning_samples",
    )

    op.drop_index(
        "ix_ai_learning_samples_account_id",
        table_name="ai_learning_samples",
    )

    op.drop_index(
        "ix_ai_learning_samples_user_id",
        table_name="ai_learning_samples",
    )

    op.drop_index(
        "ix_ai_learning_samples_decision_id",
        table_name="ai_learning_samples",
    )

    op.drop_table(
        "ai_learning_samples"
    )


    op.drop_index(
        "ix_ai_trade_decisions_strategy",
        table_name="ai_trade_decisions",
    )

    op.drop_index(
        "ix_ai_trade_decisions_account_status",
        table_name="ai_trade_decisions",
    )

    op.drop_index(
        "ix_ai_trade_decisions_account_created",
        table_name="ai_trade_decisions",
    )

    op.drop_index(
        "ix_ai_trade_decisions_account_id",
        table_name="ai_trade_decisions",
    )

    op.drop_index(
        "ix_ai_trade_decisions_user_id",
        table_name="ai_trade_decisions",
    )

    op.drop_table(
        "ai_trade_decisions"
    )
