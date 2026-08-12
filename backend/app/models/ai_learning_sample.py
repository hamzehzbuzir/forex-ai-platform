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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AILearningSample(Base):
    """
    Result of one CLOSED demo trade linked to the exact
    AI decision that existed before entry.
    """

    __tablename__ = "ai_learning_samples"

    __table_args__ = (
        UniqueConstraint(
            "decision_id",
            name="uq_ai_learning_samples_decision",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    decision_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "ai_trade_decisions.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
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

    mt5_position_ticket: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    result: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    exit_price: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    gross_profit: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
        default=0,
    )

    commission: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
        default=0,
    )

    swap: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
        default=0,
    )

    fee: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
        default=0,
    )

    net_profit: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
        default=0,
    )

    holding_seconds: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    mae: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    mfe: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    exit_reason: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    why_win: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    why_loss: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    post_trade_analysis: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    learning_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="COLLECTED",
    )

    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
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
