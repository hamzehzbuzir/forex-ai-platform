from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class AIShadowOpinion(Base):
    """Falcon's second opinion on a trade candidate - recorded, never obeyed.

    For every candidate that survives build_candidate, the demo runner asks
    an advisor that sits outside the strategy stack: the Kronos candlestick
    foundation model (probability that the take-profit is reached before
    the stop-loss, from sampled future paths) and, when an Anthropic key
    and daily budget allow it, a Claude review of the whole setup.

    The opinion has no effect on whether the trade is placed. It exists so
    that, after enough trades, "would following Falcon have done better?"
    can be answered from data instead of from a sales video. Only once that
    answer is yes should the advisor be allowed to block or size trades.

    Not foreign-keyed to ai_trade_decisions: most candidates never become a
    decision (ranking, slot limits, governance). decision_id is filled in
    when one does.
    """

    __tablename__ = "ai_shadow_opinions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("mt5_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    decision_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)

    # When the runner asked (the advisor itself runs in the background).
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="shadow")

    # ---- the candidate as the strategy stack proposed it ----
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    candle_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    entry_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    stop_loss: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    take_profit: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    risk_reward: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    final_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_regime: Mapped[str | None] = mapped_column(String(32), nullable=True)
    session: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # ---- Kronos ----
    # OK, TIMEOUT, ERROR, DISABLED
    kronos_status: Mapped[str] = mapped_column(String(16), nullable=False)
    kronos_model: Mapped[str | None] = mapped_column(String(96), nullable=True)
    kronos_p_take_profit_first: Mapped[float | None] = mapped_column(Float, nullable=True)
    kronos_p_stop_loss_first: Mapped[float | None] = mapped_column(Float, nullable=True)
    kronos_p_unresolved: Mapped[float | None] = mapped_column(Float, nullable=True)
    kronos_p_up: Mapped[float | None] = mapped_column(Float, nullable=True)
    kronos_median_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    # P(TP first | TP or SL reached) versus the break-even rate 1 / (1 + RR).
    kronos_win_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    kronos_breakeven_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    # AGREE, DISAGREE, NEUTRAL, UNAVAILABLE
    kronos_verdict: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    kronos_elapsed_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    # ---- Claude review ----
    # OK, SKIPPED, DISABLED, BUDGET, REFUSED, ERROR
    claude_status: Mapped[str] = mapped_column(String(16), nullable=False)
    claude_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claude_verdict: Mapped[str | None] = mapped_column(String(8), nullable=True)
    claude_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    claude_reasons: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    claude_risk_flags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    claude_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    claude_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    claude_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )

    # ---- combined ----
    # TAKE, WAIT, SKIP - what Falcon would have done.
    shadow_verdict: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
