from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

_TIMEFRAME_MINUTES: dict[str, int] = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
}

_MT5_HISTORY_LOCK = Lock()


class MT5HistoryError(RuntimeError):
    """Raised when MT5 history cannot be read safely."""


@dataclass(frozen=True, slots=True)
class MT5HistoryBatch:
    symbol: str
    timeframe: str
    candles: list[Candle]
    server: str
    first_candle_at: datetime
    last_candle_at: datetime
    point: float
    digits: int
    current_spread_points: float
    timestamp_mode: str = "UTC"
    server_timezone: str | None = None
    detected_offset_hours: float = 0.0


def _terminal_path() -> str:
    return os.getenv(
        "MT5_TERMINAL_PATH",
        DEFAULT_TERMINAL_PATH,
    ).strip()


def _resolve_symbol(requested_symbol: str) -> str:
    requested = requested_symbol.strip().upper()

    symbols = mt5.symbols_get()
    if symbols is None:
        raise MT5HistoryError(
            "MT5 could not return the broker symbol list. "
            f"Error: {mt5.last_error()}"
        )

    names = [symbol.name for symbol in symbols]

    exact = next(
        (name for name in names if name.upper() == requested),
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

    normalized = next(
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
    if normalized:
        return normalized

    if requested in {"XAUUSD", "GOLD"}:
        gold = next(
            (
                name
                for name in names
                if name.upper() in {"XAUUSD", "GOLD"}
            ),
            None,
        )
        if gold:
            return gold

    raise MT5HistoryError(
        f"Symbol '{requested_symbol}' was not found "
        "in the connected MT5 broker."
    )


def _configured_timestamp_mode() -> str:
    mode = os.getenv("MT5_TIMESTAMP_MODE", "AUTO").strip().upper()
    if mode not in {"AUTO", "UTC", "SERVER_WALL"}:
        raise MT5HistoryError(
            "MT5_TIMESTAMP_MODE must be AUTO, UTC, or SERVER_WALL."
        )
    return mode


def _configured_server_timezone(server: str) -> str | None:
    configured = os.getenv("MT5_SERVER_TIMEZONE", "").strip()
    if configured:
        return configured

    # MetaQuotes-Demo normally uses Eastern European broker-server time:
    # UTC+2 in winter and UTC+3 in summer. Europe/Athens models that DST rule.
    if "METAQUOTES-DEMO" in server.upper():
        return "Europe/Athens"

    return None


def _zoneinfo(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise MT5HistoryError(
            f"Unknown MT5 server timezone '{name}'. "
            "Use an IANA timezone such as Europe/Athens."
        ) from exc


def _server_wall_to_utc(timestamp: int, zone: ZoneInfo) -> datetime:
    """
    Interpret a numeric MT5 timestamp as broker-server wall-clock time.

    Some MT5 environments expose a number whose displayed UTC representation
    is actually the broker server's local wall time. Re-attaching the broker
    timezone and converting to UTC corrects the timestamp while preserving
    historical DST changes.
    """
    pseudo_utc = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    server_wall = pseudo_utc.replace(tzinfo=None)
    return server_wall.replace(tzinfo=zone).astimezone(timezone.utc)


def _choose_timestamp_policy(
    *,
    raw_timestamps: list[int],
    server: str,
    timeframe_key: str,
) -> tuple[str, str | None, float]:
    mode = _configured_timestamp_mode()
    timezone_name = _configured_server_timezone(server)

    if mode == "UTC":
        return "UTC", None, 0.0

    if timezone_name is None:
        if mode == "SERVER_WALL":
            raise MT5HistoryError(
                "MT5_TIMESTAMP_MODE=SERVER_WALL requires "
                "MT5_SERVER_TIMEZONE."
            )
        return "UTC", None, 0.0

    zone = _zoneinfo(timezone_name)
    latest_raw = datetime.fromtimestamp(
        max(raw_timestamps),
        tz=timezone.utc,
    )
    latest_corrected = _server_wall_to_utc(
        max(raw_timestamps),
        zone,
    )
    now_utc = datetime.now(timezone.utc)
    interval = timedelta(
        minutes=_TIMEFRAME_MINUTES[timeframe_key],
    )

    offset_hours = round(
        (latest_raw - latest_corrected).total_seconds() / 3600.0,
        2,
    )

    if mode == "SERVER_WALL":
        return "SERVER_WALL_TO_UTC", timezone_name, offset_hours

    # AUTO only converts when the raw latest bar is implausibly in the future
    # and the timezone-corrected bar is plausibly recent.
    raw_is_future = latest_raw > now_utc + interval
    corrected_is_plausible = (
        latest_corrected <= now_utc + interval
        and latest_corrected >= now_utc - max(
            timedelta(days=3),
            interval * 10,
        )
    )

    if raw_is_future and corrected_is_plausible:
        return "AUTO_SERVER_WALL_TO_UTC", timezone_name, offset_hours

    return "UTC", None, 0.0


def read_historical_candles(
    *,
    symbol: str,
    timeframe: str,
    count: int,
) -> MT5HistoryBatch:
    """
    Read completed historical candles and symbol metadata from MT5.

    This service is strictly read-only. It never calls order_send or any
    order-management function.
    """
    timeframe_key = timeframe.strip().upper()
    mt5_timeframe = _TIMEFRAMES.get(timeframe_key)

    if mt5_timeframe is None:
        raise MT5HistoryError(
            "Supported timeframes: M1, M5, M15, M30, H1, H4, D1."
        )

    if count < 200 or count > 100000:
        raise MT5HistoryError(
            "Historical candle count must be between 200 and 100000."
        )

    with _MT5_HISTORY_LOCK:
        if not mt5.initialize(path=_terminal_path()):
            code, message = mt5.last_error()
            raise MT5HistoryError(
                "MT5 initialization failed: "
                f"{code} - {message}"
            )

        try:
            terminal = mt5.terminal_info()
            account = mt5.account_info()

            if terminal is None or not terminal.connected:
                raise MT5HistoryError(
                    "The MT5 terminal is not connected."
                )

            if account is None:
                raise MT5HistoryError(
                    "No MT5 account is logged in."
                )

            resolved_symbol = _resolve_symbol(symbol)

            if not mt5.symbol_select(resolved_symbol, True):
                raise MT5HistoryError(
                    f"MT5 could not select {resolved_symbol}. "
                    f"Error: {mt5.last_error()}"
                )

            symbol_info = mt5.symbol_info(resolved_symbol)
            if symbol_info is None:
                raise MT5HistoryError(
                    f"MT5 could not read metadata for {resolved_symbol}. "
                    f"Error: {mt5.last_error()}"
                )

            point = float(symbol_info.point or 0.0)
            if point <= 0.0:
                raise MT5HistoryError(
                    f"MT5 returned an invalid point size for {resolved_symbol}."
                )

            digits = int(symbol_info.digits)
            current_spread_points = float(symbol_info.spread or 0.0)

            # Position 1 skips the current unfinished candle.
            rates = mt5.copy_rates_from_pos(
                resolved_symbol,
                mt5_timeframe,
                1,
                count,
            )

            if rates is None:
                raise MT5HistoryError(
                    "MT5 could not load historical candles. "
                    f"Error: {mt5.last_error()}"
                )

            if len(rates) < 200:
                raise MT5HistoryError(
                    f"MT5 returned only {len(rates)} candles. "
                    "At least 200 completed candles are required."
                )

            raw_timestamps = [int(rate["time"]) for rate in rates]
            server = str(account.server)
            timestamp_mode, server_timezone, detected_offset_hours = (
                _choose_timestamp_policy(
                    raw_timestamps=raw_timestamps,
                    server=server,
                    timeframe_key=timeframe_key,
                )
            )

            zone = (
                _zoneinfo(server_timezone)
                if server_timezone is not None
                else None
            )

            def normalize_timestamp(value: int) -> datetime:
                if zone is not None:
                    return _server_wall_to_utc(value, zone)
                return datetime.fromtimestamp(value, tz=timezone.utc)

            candles = [
                Candle(
                    timestamp=normalize_timestamp(int(rate["time"])),
                    open=float(rate["open"]),
                    high=float(rate["high"]),
                    low=float(rate["low"]),
                    close=float(rate["close"]),
                    volume=float(rate["tick_volume"]),
                )
                for rate in rates
            ]

            candles.sort(key=lambda candle: candle.timestamp)

            return MT5HistoryBatch(
                symbol=resolved_symbol,
                timeframe=timeframe_key,
                candles=candles,
                server=server,
                first_candle_at=candles[0].timestamp,
                last_candle_at=candles[-1].timestamp,
                point=point,
                digits=digits,
                current_spread_points=current_spread_points,
                timestamp_mode=timestamp_mode,
                server_timezone=server_timezone,
                detected_offset_hours=detected_offset_hours,
            )
        finally:
            mt5.shutdown()
