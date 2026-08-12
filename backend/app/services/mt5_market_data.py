from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock

from app.integrations.mt5 import mt5
from app.schemas.ai_analysis import Candle

DEFAULT_TERMINAL_PATH = (
    r"C:\Program Files\MetaTrader 5\terminal64.exe"
)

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


class MT5MarketDataError(RuntimeError):
    """Raised when read-only MT5 market data cannot be loaded."""


@dataclass(frozen=True, slots=True)
class MT5CandleBatch:
    symbol: str
    timeframe: str
    candles: list[Candle]
    latest_candle_at: datetime
    server: str
    currency: str


def _terminal_path() -> str:
    return os.getenv(
        "MT5_TERMINAL_PATH",
        DEFAULT_TERMINAL_PATH,
    ).strip()


def _resolve_symbol(
    requested_symbol: str,
) -> str:
    requested = requested_symbol.strip().upper()

    symbols = mt5.symbols_get()
    if symbols is None:
        raise MT5MarketDataError(
            "MT5 could not return the broker symbol list. "
            f"Error: {mt5.last_error()}"
        )

    names = [symbol.name for symbol in symbols]

    exact = next(
        (
            name
            for name in names
            if name.upper() == requested
        ),
        None,
    )
    if exact:
        return exact

    compact_requested = (
        requested
        .replace("/", "")
        .replace("-", "")
        .replace("_", "")
    )

    normalized_match = next(
        (
            name
            for name in names
            if (
                name.upper()
                .replace("/", "")
                .replace("-", "")
                .replace("_", "")
                == compact_requested
            )
        ),
        None,
    )
    if normalized_match:
        return normalized_match

    if requested in {"XAUUSD", "GOLD"}:
        gold_match = next(
            (
                name
                for name in names
                if name.upper() in {"XAUUSD", "GOLD"}
            ),
            None,
        )
        if gold_match:
            return gold_match

    raise MT5MarketDataError(
        f"Symbol '{requested_symbol}' was not found "
        "in the connected MT5 broker."
    )


def read_completed_candles(
    *,
    symbol: str,
    timeframe: str,
    count: int = 80,
) -> MT5CandleBatch:
    """
    Read completed candles from the locally logged-in MT5 terminal.

    This function does not send, modify, or close orders.
    """
    timeframe_key = timeframe.strip().upper()
    mt5_timeframe = _TIMEFRAMES.get(timeframe_key)

    if mt5_timeframe is None:
        raise MT5MarketDataError(
            "Supported timeframes: "
            "M1, M5, M15, M30, H1, H4, D1."
        )

    if count < 60 or count > 500:
        raise MT5MarketDataError(
            "Candle count must be between 60 and 500."
        )

    with _MT5_LOCK:
        initialized = mt5.initialize(
            path=_terminal_path()
        )
        if not initialized:
            code, message = mt5.last_error()
            raise MT5MarketDataError(
                "MT5 initialization failed: "
                f"{code} - {message}"
            )

        try:
            terminal = mt5.terminal_info()
            account = mt5.account_info()

            if terminal is None or not terminal.connected:
                raise MT5MarketDataError(
                    "The MT5 terminal is not connected."
                )

            if account is None:
                raise MT5MarketDataError(
                    "No MT5 account is logged in."
                )

            resolved_symbol = _resolve_symbol(symbol)

            if not mt5.symbol_select(
                resolved_symbol,
                True,
            ):
                raise MT5MarketDataError(
                    f"MT5 could not select {resolved_symbol}. "
                    f"Error: {mt5.last_error()}"
                )

            # Position 1 skips the current unfinished candle.
            rates = mt5.copy_rates_from_pos(
                resolved_symbol,
                mt5_timeframe,
                1,
                count,
            )

            if rates is None:
                raise MT5MarketDataError(
                    "MT5 could not load candles. "
                    f"Error: {mt5.last_error()}"
                )

            if len(rates) < 60:
                raise MT5MarketDataError(
                    f"MT5 returned only {len(rates)} candles. "
                    "At least 60 completed candles are required."
                )

            candles = [
                Candle(
                    timestamp=datetime.fromtimestamp(
                        int(rate["time"]),
                        tz=timezone.utc,
                    ),
                    open=float(rate["open"]),
                    high=float(rate["high"]),
                    low=float(rate["low"]),
                    close=float(rate["close"]),
                    volume=float(rate["tick_volume"]),
                )
                for rate in rates
            ]

            return MT5CandleBatch(
                symbol=resolved_symbol,
                timeframe=timeframe_key,
                candles=candles,
                latest_candle_at=candles[-1].timestamp,
                server=str(account.server),
                currency=str(account.currency),
            )
        finally:
            mt5.shutdown()
