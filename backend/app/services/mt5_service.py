from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.config import settings


class MT5ConnectionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class MT5PositionData:
    ticket: int
    identifier: int | None
    magic: int | None
    reason: int | None

    symbol: str
    side: str
    volume: float

    entry_price: float
    current_price: float
    stop_loss: float | None
    take_profit: float | None

    profit: float
    swap: float

    comment: str | None
    external_id: str | None

    opened_at: datetime
    broker_updated_at: datetime | None
    captured_at: datetime


@dataclass(frozen=True, slots=True)
class MT5DealData:
    deal_ticket: int
    order_ticket: int | None
    position_id: int | None
    time_msc: int | None

    deal_type: int
    entry_type: int

    magic: int | None
    reason: int | None

    symbol: str | None

    volume: float
    price: float

    commission: float
    swap: float
    profit: float
    fee: float

    comment: str | None
    external_id: str | None

    executed_at: datetime
    captured_at: datetime


@dataclass(frozen=True, slots=True)
class MT5AccountSnapshot:
    connected_at: datetime
    synced_at: datetime | None = None

    broker_company: str | None = None
    currency: str | None = None
    leverage: int | None = None

    balance: float | None = None
    equity: float | None = None
    profit: float | None = None

    margin: float | None = None
    margin_free: float | None = None
    margin_level: float | None = None

    trade_allowed: bool | None = None
    trade_expert: bool | None = None

    # Ground truth from the broker itself (MT5 account_info().trade_mode):
    # 0 = DEMO, 1 = CONTEST, 2 = REAL. This is never guessed or taken from
    # user input - it is what the broker's own server reports once we are
    # actually logged in, so it is the authoritative answer to "is this a
    # demo or a real-money account?".
    is_demo: bool | None = None
    broker_trade_mode_label: str | None = None

    positions_count: int | None = None
    orders_count: int | None = None

    positions: tuple[MT5PositionData, ...] = ()
    deals: tuple[MT5DealData, ...] = ()


_MT5_LOCK = threading.Lock()


def _validate_fields(
    *,
    broker_name: str,
    server_name: str,
    account_number: str,
    trading_password: str,
) -> None:
    if not all(
        (
            broker_name.strip(),
            server_name.strip(),
            account_number.strip(),
            trading_password,
        )
    ):
        raise MT5ConnectionError(
            "All MT5 connection fields are required."
        )


def _parse_login(account_number: str) -> int:
    normalized = account_number.strip()

    if not normalized.isdigit():
        raise MT5ConnectionError(
            "MT5 account number must contain digits only."
        )

    return int(normalized)


def _optional_price(value: float) -> float | None:
    number = float(value)

    if number == 0.0:
        return None

    return number


def _position_from_mt5(
    position,
    mt5,
    captured_at: datetime,
) -> MT5PositionData:

    position_type = int(position.type)

    if position_type == int(mt5.POSITION_TYPE_BUY):
        side = "BUY"
    elif position_type == int(mt5.POSITION_TYPE_SELL):
        side = "SELL"
    else:
        side = "UNKNOWN"

    opened_at = datetime.fromtimestamp(
        int(position.time),
        tz=UTC,
    )

    update_timestamp = int(
        getattr(position, "time_update", 0) or 0
    )

    broker_updated_at = (
        datetime.fromtimestamp(
            update_timestamp,
            tz=UTC,
        )
        if update_timestamp > 0
        else None
    )

    comment = str(
        getattr(position, "comment", "") or ""
    ).strip()

    external_id = str(
        getattr(position, "external_id", "") or ""
    ).strip()

    return MT5PositionData(
        ticket=int(position.ticket),
        identifier=(
            int(position.identifier)
            if getattr(position, "identifier", None)
            is not None
            else None
        ),
        magic=(
            int(position.magic)
            if getattr(position, "magic", None)
            is not None
            else None
        ),
        reason=(
            int(position.reason)
            if getattr(position, "reason", None)
            is not None
            else None
        ),
        symbol=str(position.symbol).strip(),
        side=side,
        volume=float(position.volume),
        entry_price=float(position.price_open),
        current_price=float(position.price_current),
        stop_loss=_optional_price(position.sl),
        take_profit=_optional_price(position.tp),
        profit=float(position.profit),
        swap=float(position.swap),
        comment=comment or None,
        external_id=external_id or None,
        opened_at=opened_at,
        broker_updated_at=broker_updated_at,
        captured_at=captured_at,
    )


def _optional_int(value) -> int | None:
    if value is None:
        return None

    number = int(value)

    if number == 0:
        return None

    return number


def _deal_from_mt5(
    deal,
    captured_at: datetime,
) -> MT5DealData:

    symbol = str(
        getattr(deal, "symbol", "") or ""
    ).strip()

    comment = str(
        getattr(deal, "comment", "") or ""
    ).strip()

    external_id = str(
        getattr(deal, "external_id", "") or ""
    ).strip()

    executed_at = datetime.fromtimestamp(
        int(deal.time),
        tz=UTC,
    )

    return MT5DealData(
        deal_ticket=int(deal.ticket),

        order_ticket=_optional_int(
            getattr(deal, "order", None)
        ),

        position_id=_optional_int(
            getattr(deal, "position_id", None)
        ),

        time_msc=_optional_int(
            getattr(deal, "time_msc", None)
        ),

        deal_type=int(deal.type),
        entry_type=int(deal.entry),

        magic=_optional_int(
            getattr(deal, "magic", None)
        ),

        reason=(
            int(deal.reason)
            if getattr(deal, "reason", None)
            is not None
            else None
        ),

        symbol=symbol or None,

        volume=float(
            getattr(deal, "volume", 0.0) or 0.0
        ),

        price=float(
            getattr(deal, "price", 0.0) or 0.0
        ),

        commission=float(
            getattr(deal, "commission", 0.0)
            or 0.0
        ),

        swap=float(
            getattr(deal, "swap", 0.0)
            or 0.0
        ),

        profit=float(
            getattr(deal, "profit", 0.0)
            or 0.0
        ),

        fee=float(
            getattr(deal, "fee", 0.0)
            or 0.0
        ),

        comment=comment or None,
        external_id=external_id or None,

        executed_at=executed_at,
        captured_at=captured_at,
    )


def _real_mt5_connection(
    *,
    broker_name: str,
    server_name: str,
    account_number: str,
    trading_password: str,
    terminal_path: str | None = None,
) -> MT5AccountSnapshot:

    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        raise MT5ConnectionError(
            "MetaTrader5 Python package is not installed."
        ) from exc

    login = _parse_login(account_number)
    requested_server = server_name.strip()

    _ = broker_name.strip()

    with _MT5_LOCK:
        initialized = False

        try:
            # Only pass path= when a dedicated terminal is configured for
            # this account - omitting the kwarg entirely (rather than
            # passing path=None) preserves today's exact behaviour of
            # binding whatever single terminal is already running, for
            # accounts that haven't been assigned their own terminal yet.
            init_kwargs: dict[str, object] = dict(
                login=login,
                password=trading_password,
                server=requested_server,
                timeout=15_000,
            )

            if terminal_path:
                init_kwargs["path"] = terminal_path

            initialized = mt5.initialize(**init_kwargs)

            if not initialized:
                raise MT5ConnectionError(
                    "MT5 connection failed. "
                    f"MT5 error: {mt5.last_error()}"
                )

            terminal = mt5.terminal_info()

            if terminal is None:
                raise MT5ConnectionError(
                    "MT5 terminal information is unavailable."
                )

            if not bool(terminal.connected):
                raise MT5ConnectionError(
                    "MT5 terminal is not connected to the broker."
                )

            account = mt5.account_info()

            if account is None:
                raise MT5ConnectionError(
                    "MT5 account information is unavailable. "
                    f"MT5 error: {mt5.last_error()}"
                )

            if int(account.login) != login:
                raise MT5ConnectionError(
                    "Connected MT5 account does not match "
                    "the requested account number."
                )

            actual_server = str(account.server).strip()

            if (
                actual_server.casefold()
                != requested_server.casefold()
            ):
                raise MT5ConnectionError(
                    "Connected MT5 server does not match "
                    "the requested server."
                )

            if not bool(account.trade_allowed):
                raise MT5ConnectionError(
                    "Trading is not allowed for this MT5 login."
                )

            positions = mt5.positions_get()

            if positions is None:
                raise MT5ConnectionError(
                    "MT5 positions could not be read. "
                    f"MT5 error: {mt5.last_error()}"
                )

            orders = mt5.orders_get()

            if orders is None:
                raise MT5ConnectionError(
                    "MT5 pending orders could not be read. "
                    f"MT5 error: {mt5.last_error()}"
                )

            now = datetime.now(UTC)

            # Full MT5 account-history baseline.
            # MT5 itself was introduced well after this date,
            # so this safely covers the account's MT5 lifetime.
            history_from = datetime(
                2000,
                1,
                1,
                tzinfo=UTC,
            )

            deals = mt5.history_deals_get(
                history_from,
                now,
            )

            if deals is None:
                raise MT5ConnectionError(
                    "MT5 deal history could not be read. "
                    f"MT5 error: {mt5.last_error()}"
                )

            deal_data = tuple(
                _deal_from_mt5(
                    deal,
                    now,
                )
                for deal in deals
            )

            position_data = tuple(
                _position_from_mt5(
                    position,
                    mt5,
                    now,
                )
                for position in positions
            )

            # Authoritative real/demo detection straight from the broker.
            # ACCOUNT_TRADE_MODE_DEMO = 0, ACCOUNT_TRADE_MODE_CONTEST = 1,
            # ACCOUNT_TRADE_MODE_REAL = 2. We never infer this from the
            # server name or from what the user picked in the UI - MT5
            # tells us directly once mt5.account_info() succeeds.
            trade_mode_value = int(
                getattr(account, "trade_mode", 0)
            )

            trade_mode_labels = {
                0: "DEMO",
                1: "CONTEST",
                2: "REAL",
            }

            broker_trade_mode_label = (
                trade_mode_labels.get(
                    trade_mode_value,
                    "UNKNOWN",
                )
            )

            return MT5AccountSnapshot(
                connected_at=now,
                synced_at=now,

                is_demo=(trade_mode_value == 0),
                broker_trade_mode_label=broker_trade_mode_label,

                broker_company=(
                    str(account.company).strip()
                    if account.company
                    else None
                ),

                currency=(
                    str(account.currency).strip()
                    if account.currency
                    else None
                ),

                leverage=int(account.leverage),

                balance=float(account.balance),
                equity=float(account.equity),
                profit=float(account.profit),

                margin=float(account.margin),
                margin_free=float(account.margin_free),
                margin_level=float(account.margin_level),

                trade_allowed=bool(
                    account.trade_allowed
                ),

                trade_expert=bool(
                    account.trade_expert
                ),

                positions_count=len(positions),
                orders_count=len(orders),
                positions=position_data,
                deals=deal_data,
            )

        finally:
            if initialized:
                mt5.shutdown()


async def verify_mt5_connection(
    *,
    broker_name: str,
    server_name: str,
    account_number: str,
    trading_password: str,
    terminal_path: str | None = None,
) -> MT5AccountSnapshot:

    _validate_fields(
        broker_name=broker_name,
        server_name=server_name,
        account_number=account_number,
        trading_password=trading_password,
    )

    mode = settings.mt5_connector_mode.strip().lower()

    if mode == "disabled":
        raise MT5ConnectionError(
            "MT5 connection is temporarily unavailable while the dedicated "
            "Windows trading worker is offline."
        )

    if mode == "mock":
        return MT5AccountSnapshot(
            connected_at=datetime.now(UTC),
        )

    if mode != "real":
        raise MT5ConnectionError(
            f"Unsupported MT5 connector mode: {mode}"
        )

    return await asyncio.to_thread(
        _real_mt5_connection,
        broker_name=broker_name,
        server_name=server_name,
        account_number=account_number,
        trading_password=trading_password,
        terminal_path=terminal_path,
    )
