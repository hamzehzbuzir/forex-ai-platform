from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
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


class MT5Deal(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "mt5_deals"

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "deal_ticket",
            name="uq_mt5_deals_account_ticket",
        ),
        Index(
            "ix_mt5_deals_account_executed_at",
            "account_id",
            "executed_at",
        ),
        Index(
            "ix_mt5_deals_account_position",
            "account_id",
            "position_id",
        ),
    )

    # --------------------------------------------------------
    # Ownership / account isolation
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
    # Raw MT5 deal identity
    # --------------------------------------------------------

    deal_ticket: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    order_ticket: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    position_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    time_msc: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    deal_type: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    entry_type: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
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
    # Execution details
    # --------------------------------------------------------

    symbol: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    volume: Mapped[Decimal] = mapped_column(
        Numeric(16, 4),
        nullable=False,
    )

    price: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    commission: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    swap: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    profit: Mapped[Decimal] = mapped_column(
        Numeric(24, 8),
        nullable=False,
    )

    fee: Mapped[Decimal] = mapped_column(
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
    # Time
    # --------------------------------------------------------

    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
