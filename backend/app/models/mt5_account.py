from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    ConnectionStatus,
    TradingMode,
)
from app.database.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)

if TYPE_CHECKING:
    from app.models.user import User


class MT5Account(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "mt5_accounts"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "account_fingerprint",
            name="uq_mt5_accounts_user_fingerprint",
        ),
        CheckConstraint(
            "maximum_open_trades >= 1 "
            "AND maximum_open_trades <= 10",
            name="ck_mt5_accounts_maximum_open_trades",
        ),
        CheckConstraint(
            "risk_per_trade_percent >= 0.25 "
            "AND risk_per_trade_percent <= 1.00",
            name="ck_mt5_accounts_risk_per_trade_percent",
        ),
        CheckConstraint(
            "maximum_daily_loss_percent >= 1.00 "
            "AND maximum_daily_loss_percent <= 10.00",
            name="ck_mt5_accounts_maximum_daily_loss_percent",
        ),
        UniqueConstraint(
            "terminal_path",
            name="uq_mt5_accounts_terminal_path",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        index=True,
        nullable=False,
    )

    account_name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
    )

    broker_name: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
    )

    server_name: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
    )

    encrypted_account_number: Mapped[str] = (
        mapped_column(
            String(1024),
            nullable=False,
        )
    )

    account_fingerprint: Mapped[str] = mapped_column(
        String(64),
        index=True,
        nullable=False,
    )

    trading_mode: Mapped[TradingMode] = mapped_column(
        Enum(
            TradingMode,
            name="trading_mode",
            native_enum=False,
        ),
        default=TradingMode.DEMO,
        nullable=False,
    )

    connection_status: Mapped[
        ConnectionStatus
    ] = mapped_column(
        Enum(
            ConnectionStatus,
            name="connection_status",
            native_enum=False,
        ),
        default=ConnectionStatus.DISCONNECTED,
        index=True,
        nullable=False,
    )

    last_connected_at: Mapped[
        datetime | None
    ] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    broker_company: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
    )

    currency: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    leverage: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    balance: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    equity: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    profit: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    margin: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    margin_free: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    margin_level: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 8),
        nullable=True,
    )

    trade_allowed: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )

    trade_expert: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )

    positions_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    orders_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # Trader-controlled maximum number of
    # simultaneously open trades for this
    # MT5 account.
    maximum_open_trades: Mapped[int] = mapped_column(
        Integer,
        default=10,
        server_default="10",
        nullable=False,
    )

    # User-selected safety ceilings. The runner reads these values directly
    # from PostgreSQL before analysis and immediately before order execution.
    risk_per_trade_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        default=Decimal("0.25"),
        server_default="0.25",
        nullable=False,
    )

    maximum_daily_loss_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        default=Decimal("2.00"),
        server_default="2.00",
        nullable=False,
    )

    ai_trading_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )

    last_synced_at: Mapped[
        datetime | None
    ] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Absolute path to this account's own installed MT5 terminal
    # (e.g. C:\MT5\{account_id}\terminal64.exe), so multiple accounts can
    # each run against a dedicated terminal instance concurrently on the
    # same machine. NULL means "use the runner's default shared terminal
    # install" - required for backward compatibility with accounts created
    # before multi-terminal support existed.
    terminal_path: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    user: Mapped["User"] = relationship(
        back_populates="mt5_accounts"
    )
