from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class AISignalEvaluation(Base):
    """Every strategy signal and what happened to it - including the ones
    that were rejected before ever becoming an order.

    Why this exists (2026-09-10): until now the only thing persisted was
    a decision that actually reached order placement. Every rejection was
    printed to the console and then discarded forever. That cost real
    understanding twice: the reason 85% of signals never traded had to be
    rediscovered by adding counters to a backtest script, and the six
    strategies retired in early September had all been approved on
    numbers that never reflected the gates they actually ran through.

    It is also the missing training data. The learning pipeline has ~98
    samples, ~90% of them from a strategy that has since been retired,
    because only executed trades were ever recorded. Rejected signals are
    the more informative half - they are what teaches a filter which
    setups NOT to take - and the system was throwing thousands of them
    away every month.

    Scope is deliberately "a strategy produced a signal, then what",
    not every evaluation. Logging all no-ops would add ~14k rows a day of
    almost pure noise; logging signal outcomes is orders of magnitude
    smaller and carries all the information.

    Deliberately NOT foreign-keyed to ai_trade_decisions: most rows here
    never become a decision at all. When one does, decision_id links them.
    """

    __tablename__ = "ai_signal_evaluations"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "mt5_accounts.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    # Set only when the signal survived every gate and became a real
    # decision, which is the minority of rows.
    decision_id: Mapped[UUID | None] = mapped_column(
        nullable=True,
        index=True,
    )

    # ---- what produced the signal ----
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)

    # Close time of the candle the strategy actually decided on, which is
    # what makes a run reproducible after the fact.
    candle_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # ---- market state at decision time ----
    market_regime: Mapped[str | None] = mapped_column(String(32), nullable=True)
    session: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bid: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    ask: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    spread_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    open_risk_percent: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)

    # ---- levels the strategy itself proposed ----
    raw_entry: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    raw_stop_loss: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    raw_take_profit: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)

    # ---- levels after the live SL/TP rebuild, which replaces them ----
    final_entry: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    final_stop_loss: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    final_take_profit: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    final_risk_reward: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)

    # ---- verdict ----
    # ACCEPTED, or the gate that killed it: REGIME, ZONE_DISTANCE,
    # PRECISION_PLAN, RR_TOO_LOW, SPREAD_VS_STOP, SYMBOL_BUSY,
    # FOREIGN_POSITION, NOT_VALIDATED, RISK_CAP, NEWS_BLACKOUT,
    # SWAP_UNSUITABLE, ERROR.
    outcome: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Indicator snapshot from the signal, kept as-is so features can be
    # rebuilt later without re-deriving them from candles.
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )
