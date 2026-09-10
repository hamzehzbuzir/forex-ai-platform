"""add ai_signal_evaluations - shadow log of every signal and its fate

Until now only decisions that reached order placement were persisted;
every rejection was printed to the console and lost. That is both the
missing diagnostic trail and the missing training data - rejected
signals are what teach a filter which setups not to take.

Revision ID: 0013_ai_signal_evaluations
Revises: 0012_mt5_account_terminal_path
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0013_ai_signal_evaluations"
down_revision: str | None = "0012_mt5_account_terminal_path"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_signal_evaluations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt5_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("strategy", sa.String(length=64), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("market_regime", sa.String(length=32), nullable=True),
        sa.Column("session", sa.String(length=32), nullable=True),
        sa.Column("bid", sa.Numeric(24, 8), nullable=True),
        sa.Column("ask", sa.Numeric(24, 8), nullable=True),
        sa.Column("spread_price", sa.Numeric(24, 8), nullable=True),
        sa.Column("open_risk_percent", sa.Numeric(12, 6), nullable=True),
        sa.Column("raw_entry", sa.Numeric(24, 8), nullable=True),
        sa.Column("raw_stop_loss", sa.Numeric(24, 8), nullable=True),
        sa.Column("raw_take_profit", sa.Numeric(24, 8), nullable=True),
        sa.Column("final_entry", sa.Numeric(24, 8), nullable=True),
        sa.Column("final_stop_loss", sa.Numeric(24, 8), nullable=True),
        sa.Column("final_take_profit", sa.Numeric(24, 8), nullable=True),
        sa.Column("final_risk_reward", sa.Numeric(12, 4), nullable=True),
        sa.Column("outcome", sa.String(length=48), nullable=False),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("executed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("meta", sa.JSON(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_index(
        "ix_ai_signal_evaluations_account_id",
        "ai_signal_evaluations",
        ["account_id"],
    )
    op.create_index(
        "ix_ai_signal_evaluations_decision_id",
        "ai_signal_evaluations",
        ["decision_id"],
    )
    op.create_index(
        "ix_ai_signal_evaluations_symbol",
        "ai_signal_evaluations",
        ["symbol"],
    )
    op.create_index(
        "ix_ai_signal_evaluations_strategy",
        "ai_signal_evaluations",
        ["strategy"],
    )
    op.create_index(
        "ix_ai_signal_evaluations_outcome",
        "ai_signal_evaluations",
        ["outcome"],
    )
    op.create_index(
        "ix_ai_signal_evaluations_evaluated_at",
        "ai_signal_evaluations",
        ["evaluated_at"],
    )
    # The query this table exists for: "every signal this strategy
    # produced on this symbol, in order" - for rebuilding a decision
    # timeline or assembling a training set per strategy.
    op.create_index(
        "ix_ai_signal_evaluations_strategy_symbol_time",
        "ai_signal_evaluations",
        ["strategy", "symbol", "evaluated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ai_signal_evaluations_strategy_symbol_time",
        table_name="ai_signal_evaluations",
    )
    op.drop_index("ix_ai_signal_evaluations_evaluated_at", table_name="ai_signal_evaluations")
    op.drop_index("ix_ai_signal_evaluations_outcome", table_name="ai_signal_evaluations")
    op.drop_index("ix_ai_signal_evaluations_strategy", table_name="ai_signal_evaluations")
    op.drop_index("ix_ai_signal_evaluations_symbol", table_name="ai_signal_evaluations")
    op.drop_index("ix_ai_signal_evaluations_decision_id", table_name="ai_signal_evaluations")
    op.drop_index("ix_ai_signal_evaluations_account_id", table_name="ai_signal_evaluations")
    op.drop_table("ai_signal_evaluations")
