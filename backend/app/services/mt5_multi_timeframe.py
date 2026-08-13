from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock

from app.ai.feature_engine_v2 import timeframe_context_targets
from app.integrations.mt5 import mt5
from app.schemas.ai_analysis import Candle
from app.services.mt5_quote_validation import live_quote_available, quote_spread

DEFAULT_TERMINAL_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"

_TIMEFRAMES: dict[str, int] = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
}

_MT5_LOCK = Lock()


class MT5MultiTimeframeError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class MT5MultiTimeframeBatch:
    symbol: str
    timeframe: str
    candles: list[Candle]
    context_candles: dict[str, list[Candle]]
    latest_candle_at: datetime
    server: str
    currency: str
    point: float
    digits: int
    spread_points: float
    spread_price: float
    bid: float
    ask: float
    balance: float
    equity: float
    trade_allowed: bool
    trade_expert: bool
    open_positions: list[dict[str, object]]
    tick_size: float
    tick_value_per_lot: float
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float


def _terminal_path() -> str:
    return os.getenv("MT5_TERMINAL_PATH", DEFAULT_TERMINAL_PATH).strip()


def _compact(value: str) -> str:
    return "".join(character for character in value.upper() if character.isalnum())


def _resolve_symbol(requested_symbol: str) -> str:
    requested = requested_symbol.strip().upper()
    symbols = mt5.symbols_get()
    if symbols is None:
        raise MT5MultiTimeframeError(f"MT5 could not return symbols: {mt5.last_error()}")

    names = [symbol.name for symbol in symbols]
    exact = next((name for name in names if name.upper() == requested), None)
    if exact:
        return exact

    compact_requested = _compact(requested)
    normalized = next((name for name in names if _compact(name) == compact_requested), None)
    if normalized:
        return normalized

    contains = [name for name in names if compact_requested in _compact(name)]
    if len(contains) == 1:
        return contains[0]

    raise MT5MultiTimeframeError(
        f"Symbol '{requested_symbol}' was not found in the connected MT5 broker."
    )


def _read_candles(symbol: str, timeframe: str, count: int) -> list[Candle]:
    mt5_timeframe = _TIMEFRAMES.get(timeframe)
    if mt5_timeframe is None:
        raise MT5MultiTimeframeError(f"Unsupported timeframe: {timeframe}")

    rates = mt5.copy_rates_from_pos(symbol, mt5_timeframe, 1, count)
    if rates is None:
        raise MT5MultiTimeframeError(
            f"MT5 could not load {symbol} {timeframe} candles: {mt5.last_error()}"
        )

    return [
        Candle(
            timestamp=datetime.fromtimestamp(int(rate["time"]), tz=UTC),
            open=float(rate["open"]),
            high=float(rate["high"]),
            low=float(rate["low"]),
            close=float(rate["close"]),
            volume=float(rate["tick_volume"]),
        )
        for rate in rates
    ]


def read_multi_timeframe_candles(
    *,
    symbol: str,
    timeframe: str,
    primary_count: int = 200,
    context_count: int = 120,
    expected_login: int | None = None,
    expected_server: str | None = None,
    require_live_quote: bool = False,
) -> MT5MultiTimeframeBatch:
    timeframe_key = timeframe.strip().upper()
    if timeframe_key not in _TIMEFRAMES:
        raise MT5MultiTimeframeError(
            "Supported timeframes: M1, M5, M15, M30, H1, H4, D1."
        )
    if primary_count < 60 or primary_count > 500:
        raise MT5MultiTimeframeError("primary_count must be between 60 and 500.")
    if context_count < 30 or context_count > 500:
        raise MT5MultiTimeframeError("context_count must be between 30 and 500.")

    with _MT5_LOCK:
        if not mt5.initialize(path=_terminal_path()):
            code, message = mt5.last_error()
            raise MT5MultiTimeframeError(f"MT5 initialization failed: {code} - {message}")

        try:
            terminal = mt5.terminal_info()
            account = mt5.account_info()
            if terminal is None or not terminal.connected:
                raise MT5MultiTimeframeError("The MT5 terminal is not connected.")
            if account is None:
                raise MT5MultiTimeframeError("No MT5 account is logged in.")

            if (
                expected_login is not None
                and int(account.login) != int(expected_login)
            ):
                raise MT5MultiTimeframeError(
                    "The active MT5 terminal account does not match "
                    "the selected MT5 account."
                )

            if expected_server is not None:
                actual_server = str(account.server).strip()
                requested_server = expected_server.strip()

                if (
                    actual_server.casefold()
                    != requested_server.casefold()
                ):
                    raise MT5MultiTimeframeError(
                        "The active MT5 terminal server does not match "
                        "the selected MT5 account server."
                    )

            resolved = _resolve_symbol(symbol)
            if not mt5.symbol_select(resolved, True):
                raise MT5MultiTimeframeError(
                    f"MT5 could not select {resolved}: {mt5.last_error()}"
                )

            symbol_info = mt5.symbol_info(resolved)
            if symbol_info is None:
                raise MT5MultiTimeframeError(f"MT5 could not read {resolved} symbol information.")

            primary = _read_candles(resolved, timeframe_key, primary_count)
            if len(primary) < 60:
                raise MT5MultiTimeframeError(
                    f"MT5 returned only {len(primary)} primary candles; at least 60 are required."
                )

            context: dict[str, list[Candle]] = {}
            for target in timeframe_context_targets(timeframe_key):
                candles = _read_candles(resolved, target, context_count)
                if len(candles) >= 10:
                    context[target] = candles

            point = float(
                symbol_info.point or 0.0
            )

            tick = mt5.symbol_info_tick(
                resolved
            )

            if tick is None:
                raise MT5MultiTimeframeError(
                    f"MT5 could not read the latest "
                    f"{resolved} tick: "
                    f"{mt5.last_error()}"
                )

            bid = float(
                getattr(tick, "bid", 0.0)
                or 0.0
            )

            ask = float(
                getattr(tick, "ask", 0.0)
                or 0.0
            )

            has_live_quote = live_quote_available(
                bid=bid,
                ask=ask,
            )

            if (
                require_live_quote
                and not has_live_quote
            ):
                raise MT5MultiTimeframeError(
                    f"Invalid live bid/ask for "
                    f"{resolved}: "
                    f"bid={bid}, ask={ask}. "
                    "The market may be closed or "
                    "the quote may be unavailable."
                )

            if has_live_quote:
                spread_price = quote_spread(bid=bid, ask=ask)

                spread_points = (
                    spread_price / point
                    if point > 0.0
                    else 0.0
                )
            else:
                # Historical analysis can still run using
                # closed candles while the market is closed.
                spread_price = 0.0
                spread_points = 0.0

            positions = mt5.positions_get()

            if positions is None:
                raise MT5MultiTimeframeError(
                    "MT5 could not read open "
                    f"positions: {mt5.last_error()}"
                )

            open_positions = [
                {
                    "ticket": int(position.ticket),
                    "symbol": str(position.symbol),
                    "volume": float(
                        position.volume
                    ),
                    "profit": float(
                        position.profit
                    ),
                }
                for position in positions
            ]

            tick_size = float(
                getattr(
                    symbol_info,
                    "trade_tick_size",
                    0.0,
                )
                or 0.0
            )

            tick_value_base = abs(
                float(
                    getattr(
                        symbol_info,
                        "trade_tick_value",
                        0.0,
                    )
                    or 0.0
                )
            )

            tick_value_profit = abs(
                float(
                    getattr(
                        symbol_info,
                        "trade_tick_value_profit",
                        0.0,
                    )
                    or 0.0
                )
            )

            tick_value_loss = abs(
                float(
                    getattr(
                        symbol_info,
                        "trade_tick_value_loss",
                        0.0,
                    )
                    or 0.0
                )
            )

            # Conservative usable broker tick value.
            tick_value_per_lot = max(
                tick_value_base,
                tick_value_profit,
                tick_value_loss,
            )

            contract_size = float(
                getattr(
                    symbol_info,
                    "trade_contract_size",
                    0.0,
                )
                or 0.0
            )

            volume_min = float(
                getattr(
                    symbol_info,
                    "volume_min",
                    0.0,
                )
                or 0.0
            )

            volume_max = float(
                getattr(
                    symbol_info,
                    "volume_max",
                    0.0,
                )
                or 0.0
            )

            volume_step = float(
                getattr(
                    symbol_info,
                    "volume_step",
                    0.0,
                )
                or 0.0
            )

            if tick_size <= 0.0:
                raise MT5MultiTimeframeError(
                    f"Invalid broker tick size "
                    f"for {resolved}."
                )

            if tick_value_per_lot <= 0.0:
                raise MT5MultiTimeframeError(
                    f"Invalid broker tick value "
                    f"for {resolved}."
                )

            if (
                volume_min <= 0.0
                or volume_max <= 0.0
                or volume_step <= 0.0
            ):
                raise MT5MultiTimeframeError(
                    f"Invalid broker volume "
                    f"specifications for {resolved}."
                )

            return MT5MultiTimeframeBatch(
                symbol=resolved,
                timeframe=timeframe_key,
                candles=primary,
                context_candles=context,
                latest_candle_at=(
                    primary[-1].timestamp
                ),
                server=str(account.server),
                currency=str(account.currency),
                point=point,
                digits=int(symbol_info.digits),
                spread_points=spread_points,
                spread_price=spread_price,
                bid=bid,
                ask=ask,
                balance=float(account.balance),
                equity=float(account.equity),
                trade_allowed=bool(
                    account.trade_allowed
                ),
                trade_expert=bool(
                    account.trade_expert
                ),
                open_positions=open_positions,
                tick_size=tick_size,
                tick_value_per_lot=(
                    tick_value_per_lot
                ),
                contract_size=contract_size,
                volume_min=volume_min,
                volume_max=volume_max,
                volume_step=volume_step,
            )
        finally:
            mt5.shutdown()


def list_tradeable_symbols(search: str = "", limit: int = 100) -> list[dict[str, object]]:
    with _MT5_LOCK:
        if not mt5.initialize(path=_terminal_path()):
            code, message = mt5.last_error()
            raise MT5MultiTimeframeError(f"MT5 initialization failed: {code} - {message}")
        try:
            symbols = mt5.symbols_get()
            if symbols is None:
                raise MT5MultiTimeframeError(f"MT5 could not return symbols: {mt5.last_error()}")

            needle = search.strip().upper()
            result: list[dict[str, object]] = []
            for item in symbols:
                if (
                    needle
                    and needle not in item.name.upper()
                    and needle not in str(item.description).upper()
                ):
                    continue
                if int(item.trade_mode) == int(mt5.SYMBOL_TRADE_MODE_DISABLED):
                    continue
                result.append(
                    {
                        "symbol": item.name,
                        "description": str(item.description),
                        "digits": int(item.digits),
                        "point": float(item.point),
                        "spread_points": float(item.spread),
                        "visible": bool(item.visible),
                    }
                )
                if len(result) >= limit:
                    break
            return result
        finally:
            mt5.shutdown()
