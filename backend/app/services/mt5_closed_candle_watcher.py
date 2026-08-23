from __future__ import annotations

import os
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from app.integrations.mt5 import mt5


class MT5ClosedCandleWatcherError(RuntimeError):
    pass


_MT5_WATCHER_LOCK = Lock()


MT5_TIMEFRAMES = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "H1": mt5.TIMEFRAME_H1,
}


TIMEFRAME_DELTAS = {
    "M1": timedelta(minutes=1),
    "M5": timedelta(minutes=5),
    "M15": timedelta(minutes=15),
    "H1": timedelta(hours=1),
}


@dataclass(frozen=True)
class ClosedCandle:
    symbol: str
    timeframe: str

    open_time: datetime
    close_time: datetime

    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class ClosedCandleEvent:
    symbol: str
    timeframe: str

    previous_open_time: datetime
    candle: ClosedCandle


def _terminal_path() -> str:
    return os.getenv(
        "MT5_TERMINAL_PATH",
        r"C:\Program Files\MetaTrader 5\terminal64.exe",
    )


def _normalize_symbols(
    symbols: Iterable[str],
) -> tuple[str, ...]:

    clean: list[str] = []

    for symbol in symbols:
        value = str(symbol).strip().upper()

        if value and value not in clean:
            clean.append(value)

    if not clean:
        raise ValueError(
            "At least one symbol is required."
        )

    return tuple(clean)


def _normalize_timeframes(
    timeframes: Iterable[str],
) -> tuple[str, ...]:

    clean: list[str] = []

    for timeframe in timeframes:
        value = str(timeframe).strip().upper()

        if value not in MT5_TIMEFRAMES:
            raise ValueError(
                f"Unsupported timeframe: {value}"
            )

        if value not in clean:
            clean.append(value)

    if not clean:
        raise ValueError(
            "At least one timeframe is required."
        )

    return tuple(clean)


def _to_utc(
    unix_seconds: int,
) -> datetime:

    return datetime.fromtimestamp(
        int(unix_seconds),
        tz=UTC,
    )


def _initialize_with_retry(
    *,
    attempts: int = 3,
    base_delay_seconds: float = 0.5,
) -> None:
    """Retry mt5.initialize() with backoff before giving up.

    A single transient hiccup (broker-side blip, terminal briefly busy) used
    to kill the whole read immediately. This absorbs that without masking a
    genuine outage: it still raises after `attempts` failures, carrying the
    last MT5 error code/message so the caller can tell the difference.
    """

    last_code, last_message = None, None

    for attempt in range(attempts):

        if mt5.initialize(path=_terminal_path()):
            return

        last_code, last_message = mt5.last_error()

        if attempt < attempts - 1:
            time.sleep(base_delay_seconds * (2**attempt))

    raise MT5ClosedCandleWatcherError(
        f"MT5 initialize failed after {attempts} attempts: "
        f"{last_code} - {last_message}"
    )


def read_latest_closed_candles(
    *,
    symbols: Iterable[str],
    timeframes: Iterable[str] = ("M15", "H1"),
    expected_login: int | None = None,
    expected_server: str | None = None,
) -> tuple[
    dict[tuple[str, str], ClosedCandle],
    int,
    str,
]:
    """
    Read latest CLOSED candles only.

    MT5:
        position 0 = currently forming candle
        position 1 = latest completed candle

    No database writes.
    No order_check.
    No order_send.
    """

    symbols = _normalize_symbols(
        symbols
    )

    timeframes = _normalize_timeframes(
        timeframes
    )

    with _MT5_WATCHER_LOCK:

        _initialize_with_retry()

        try:

            account = mt5.account_info()

            if account is None:
                raise MT5ClosedCandleWatcherError(
                    "MT5 account_info unavailable."
                )

            login = int(account.login)
            server = str(
                account.server or ""
            )


            if (
                expected_login is not None
                and login != int(expected_login)
            ):
                raise MT5ClosedCandleWatcherError(
                    "Active MT5 login does not "
                    "match selected account."
                )


            if (
                expected_server is not None
                and server != expected_server
            ):
                raise MT5ClosedCandleWatcherError(
                    "Active MT5 server does not "
                    "match selected account."
                )


            output: dict[
                tuple[str, str],
                ClosedCandle,
            ] = {}


            for symbol in symbols:

                if not mt5.symbol_select(
                    symbol,
                    True,
                ):
                    raise MT5ClosedCandleWatcherError(
                        f"Could not select {symbol}: "
                        f"{mt5.last_error()}"
                    )


                for timeframe in timeframes:

                    rates = mt5.copy_rates_from_pos(
                        symbol,
                        MT5_TIMEFRAMES[
                            timeframe
                        ],

                        # IMPORTANT:
                        # skip currently forming candle
                        1,
                        1,
                    )


                    if (
                        rates is None
                        or len(rates) != 1
                    ):
                        raise MT5ClosedCandleWatcherError(
                            "Could not read latest closed "
                            f"{timeframe} candle for "
                            f"{symbol}: "
                            f"{mt5.last_error()}"
                        )


                    rate = rates[0]

                    open_time = _to_utc(
                        int(rate["time"])
                    )

                    close_time = (
                        open_time
                        + TIMEFRAME_DELTAS[
                            timeframe
                        ]
                    )


                    output[
                        (
                            symbol,
                            timeframe,
                        )
                    ] = ClosedCandle(
                        symbol=symbol,
                        timeframe=timeframe,

                        open_time=open_time,
                        close_time=close_time,

                        open=float(
                            rate["open"]
                        ),

                        high=float(
                            rate["high"]
                        ),

                        low=float(
                            rate["low"]
                        ),

                        close=float(
                            rate["close"]
                        ),

                        volume=float(
                            rate["tick_volume"]
                        ),
                    )


            return (
                output,
                login,
                server,
            )

        finally:
            mt5.shutdown()


class NewClosedCandleWatcher:
    """
    Watches M15 + H1 independently.

    On startup:
        prime() stores baselines only.

    poll():
        returns an event once only when a newer
        CLOSED candle appears.

    State key:
        (symbol, timeframe)
    """

    def __init__(
        self,
        *,
        symbols: Iterable[str],
        timeframes: Iterable[str] = (
            "M15",
            "H1",
        ),
        expected_login: int | None = None,
        expected_server: str | None = None,
    ) -> None:

        self.symbols = _normalize_symbols(
            symbols
        )

        self.timeframes = (
            _normalize_timeframes(
                timeframes
            )
        )

        self.expected_login = (
            expected_login
        )

        self.expected_server = (
            expected_server
        )

        self._last_seen: dict[
            tuple[str, str],
            datetime,
        ] = {}

        self._primed = False


    @property
    def primed(self) -> bool:
        return self._primed


    def prime(
        self,
    ) -> dict[
        tuple[str, str],
        ClosedCandle,
    ]:
        """
        Establish a STABLE startup baseline.

        MT5 can refresh candle history immediately
        after terminal initialization.

        A single first read can therefore be stale.

        Startup rule:
            1. Read latest CLOSED candles repeatedly.
            2. Never regress a timestamp.
            3. Require 3 stable snapshots.
            4. Store them as baseline only.
            5. Emit NO candle event during prime().
        """

        stable_reads_required = 3

        max_attempts = 12

        stability_delay_seconds = 0.35


        latest_by_key: dict[
            tuple[str, str],
            ClosedCandle,
        ] = {}


        last_signature = None

        stable_reads = 0


        for _attempt in range(
            max_attempts
        ):

            candles, _, _ = (
                read_latest_closed_candles(
                    symbols=self.symbols,
                    timeframes=self.timeframes,
                    expected_login=(
                        self.expected_login
                    ),
                    expected_server=(
                        self.expected_server
                    ),
                )
            )


            # ------------------------------------------
            # NEVER REGRESS STARTUP STATE
            # ------------------------------------------

            for key, candle in candles.items():

                previous = (
                    latest_by_key.get(
                        key
                    )
                )


                if (
                    previous is None
                    or candle.open_time
                    > previous.open_time
                ):

                    latest_by_key[
                        key
                    ] = candle


            # ------------------------------------------
            # STABILITY SIGNATURE
            # ------------------------------------------

            signature = tuple(
                sorted(
                    (
                        symbol,
                        timeframe,
                        candle.open_time,
                    )
                    for (
                        symbol,
                        timeframe
                    ), candle
                    in latest_by_key.items()
                )
            )


            if (
                signature
                == last_signature
            ):

                stable_reads += 1

            else:

                last_signature = (
                    signature
                )

                stable_reads = 1


            if (
                stable_reads
                >= stable_reads_required
            ):

                break


            time.sleep(
                stability_delay_seconds
            )


        if (
            stable_reads
            < stable_reads_required
        ):

            raise MT5ClosedCandleWatcherError(
                "MT5 closed-candle history did not "
                "stabilize during watcher startup."
            )


        expected_states = (
            len(
                self.symbols
            )
            * len(
                self.timeframes
            )
        )


        if (
            len(
                latest_by_key
            )
            != expected_states
        ):

            raise MT5ClosedCandleWatcherError(
                "Incomplete startup candle baseline: "
                f"{len(latest_by_key)}/"
                f"{expected_states} states."
            )


        self._last_seen = {
            key: candle.open_time
            for key, candle
            in latest_by_key.items()
        }


        self._primed = True


        return dict(
            latest_by_key
        )


    def stale_series(
        self,
        *,
        max_multiplier: float = 3.0,
        now: datetime | None = None,
    ) -> dict[tuple[str, str], timedelta]:
        """Return {(symbol, timeframe): overdue_by} for series that haven't
        produced a new closed candle within `max_multiplier` timeframes of
        when one was due.

        Only meaningful while the market is open: over a weekend close every
        series legitimately looks stale by this measure. Callers must gate
        this on session/market-open state before treating a hit as a feed
        or connection failure.
        """

        if not self._primed:
            raise MT5ClosedCandleWatcherError(
                "Watcher must be primed "
                "before stale_series()."
            )

        now = now or datetime.now(UTC)

        overdue: dict[tuple[str, str], timedelta] = {}

        for key, open_time in self._last_seen.items():

            _, timeframe = key

            close_time = open_time + TIMEFRAME_DELTAS[timeframe]
            allowed_gap = TIMEFRAME_DELTAS[timeframe] * max_multiplier
            age = now - close_time

            if age > allowed_gap:
                overdue[key] = age - allowed_gap

        return overdue

    def poll(
        self,
    ) -> list[ClosedCandleEvent]:

        if not self._primed:
            raise MT5ClosedCandleWatcherError(
                "Watcher must be primed "
                "before poll()."
            )


        candles, _, _ = (
            read_latest_closed_candles(
                symbols=self.symbols,
                timeframes=self.timeframes,
                expected_login=self.expected_login,
                expected_server=self.expected_server,
            )
        )


        events: list[
            ClosedCandleEvent
        ] = []


        for key, candle in candles.items():

            previous = (
                self._last_seen.get(
                    key
                )
            )


            if previous is None:

                self._last_seen[
                    key
                ] = candle.open_time

                continue


            if candle.open_time > previous:

                events.append(
                    ClosedCandleEvent(
                        symbol=candle.symbol,
                        timeframe=candle.timeframe,
                        previous_open_time=previous,
                        candle=candle,
                    )
                )

                self._last_seen[
                    key
                ] = candle.open_time


            # Same timestamp:
            # no duplicate event.
            #
            # Older timestamp:
            # never regress state.


        return sorted(
            events,
            key=lambda event: (
                event.candle.close_time,
                event.symbol,
                event.timeframe,
            ),
        )
