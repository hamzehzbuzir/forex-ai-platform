from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class MT5PositionSnapshot(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "mt5_position_snapshots"

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "ticket",
            name="uq_mt5_position_snapshots_account_ticket",
        ),
    )

    # --------------------------------------------------------
    # Ownership / isolation
    # --------------------------------------------------------

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        index=True,
        nullable=False,
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "mt5_accounts.id",
            ondelete="CASCADE",
        ),
        index=True,
        nullable=False,
    )

    # --------------------------------------------------------
    # MT5 position identity
    # --------------------------------------------------------

    ticket: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    identifier: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    magic: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    reason: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # --------------------------------------------------------
    # Position data
    # --------------------------------------------------------

    symbol: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    side: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
    )

    volume: Mapped[Decimal] = mapped_column(
        Numeric(16, 4),
        nullable=False,
    )

    entry_price: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    current_price: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    stop_loss: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    take_profit: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    profit: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    swap: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    comment: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    external_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    # --------------------------------------------------------
    # Broker timestamps / capture timestamp
    # --------------------------------------------------------

    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    broker_updated_at: Mapped[
        datetime | None
    ] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
