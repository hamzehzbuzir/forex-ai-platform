from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    JSON,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AITradeDecision(Base):
    """
    Immutable snapshot of what the AI knew BEFORE a trade.

    Important:
    strategy_raw_score is NOT the same as model_confidence.
    """

    __tablename__ = "ai_trade_decisions"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "mt5_accounts.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    timeframe: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    strategy: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    session: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    market_regime: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    direction: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    strategy_raw_score: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 8),
        nullable=True,
    )

    model_confidence: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 8),
        nullable=True,
    )

    final_confidence: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 8),
        nullable=True,
    )

    confidence_type: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    model_version: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    entry_price: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    stop_loss: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    take_profit: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    risk_reward: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6),
        nullable=True,
    )

    spread_price: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    spread_points: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 4),
        nullable=True,
    )

    risk_percent: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 6),
        nullable=True,
    )

    risk_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    lot_size: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 4),
        nullable=True,
    )

    feature_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    risk_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    setup_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    mt5_order_ticket: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    mt5_position_ticket: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="CANDIDATE",
    )

    decision_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
