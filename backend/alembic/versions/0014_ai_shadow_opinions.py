"""add ai_shadow_opinions - Falcon's recorded-but-not-obeyed second opinion

Every trade candidate gets a Kronos forecast (and, within a daily budget,
a Claude review). The opinion never changes the trade; it is stored so its
value can be measured against real outcomes before it is trusted.

Revision ID: 0014_ai_shadow_opinions
Revises: 0013_ai_signal_evaluations
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0014_ai_shadow_opinions"
down_revision: str | None = "0013_ai_signal_evaluations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_shadow_opinions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mt5_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False, server_default="shadow"),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("strategy", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("entry_price", sa.Numeric(24, 8), nullable=True),
        sa.Column("stop_loss", sa.Numeric(24, 8), nullable=True),
        sa.Column("take_profit", sa.Numeric(24, 8), nullable=True),
        sa.Column("risk_reward", sa.Numeric(12, 4), nullable=True),
        sa.Column("final_confidence", sa.Float(), nullable=True),
        sa.Column("market_regime", sa.String(length=32), nullable=True),
        sa.Column("session", sa.String(length=32), nullable=True),
        sa.Column("kronos_status", sa.String(length=16), nullable=False),
        sa.Column("kronos_model", sa.String(length=96), nullable=True),
        sa.Column("kronos_p_take_profit_first", sa.Float(), nullable=True),
        sa.Column("kronos_p_stop_loss_first", sa.Float(), nullable=True),
        sa.Column("kronos_p_unresolved", sa.Float(), nullable=True),
        sa.Column("kronos_p_up", sa.Float(), nullable=True),
        sa.Column("kronos_median_return", sa.Float(), nullable=True),
        sa.Column("kronos_win_probability", sa.Float(), nullable=True),
        sa.Column("kronos_breakeven_probability", sa.Float(), nullable=True),
        sa.Column("kronos_verdict", sa.String(length=16), nullable=False),
        sa.Column("kronos_elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("claude_status", sa.String(length=16), nullable=False),
        sa.Column("claude_model", sa.String(length=64), nullable=True),
        sa.Column("claude_verdict", sa.String(length=8), nullable=True),
        sa.Column("claude_confidence", sa.Float(), nullable=True),
        sa.Column("claude_reasons", sa.JSON(), nullable=True),
        sa.Column("claude_risk_flags", sa.JSON(), nullable=True),
        sa.Column("claude_input_tokens", sa.Integer(), nullable=True),
        sa.Column("claude_output_tokens", sa.Integer(), nullable=True),
        sa.Column("claude_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("shadow_verdict", sa.String(length=8), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("context", sa.JSON(), nullable=True),
    )

    op.create_index("ix_ai_shadow_opinions_account_id", "ai_shadow_opinions", ["account_id"])
    op.create_index("ix_ai_shadow_opinions_decision_id", "ai_shadow_opinions", ["decision_id"])
    op.create_index("ix_ai_shadow_opinions_requested_at", "ai_shadow_opinions", ["requested_at"])
    op.create_index("ix_ai_shadow_opinions_created_at", "ai_shadow_opinions", ["created_at"])
    op.create_index("ix_ai_shadow_opinions_symbol", "ai_shadow_opinions", ["symbol"])
    op.create_index("ix_ai_shadow_opinions_strategy", "ai_shadow_opinions", ["strategy"])
    op.create_index(
        "ix_ai_shadow_opinions_kronos_verdict", "ai_shadow_opinions", ["kronos_verdict"]
    )
    op.create_index(
        "ix_ai_shadow_opinions_shadow_verdict", "ai_shadow_opinions", ["shadow_verdict"]
    )


def downgrade() -> None:
    op.drop_index("ix_ai_shadow_opinions_shadow_verdict", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_kronos_verdict", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_strategy", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_symbol", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_created_at", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_requested_at", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_decision_id", table_name="ai_shadow_opinions")
    op.drop_index("ix_ai_shadow_opinions_account_id", table_name="ai_shadow_opinions")
    op.drop_table("ai_shadow_opinions")
