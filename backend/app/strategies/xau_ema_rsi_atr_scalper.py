
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from ai_trading_engine.indicators.technical import session_of


@lru_cache(maxsize=None)
def _cached_session_of(hour_timestamp: pd.Timestamp) -> str:
    return session_of(hour_timestamp)

# ============================================================
# STRATEGY METADATA
# ============================================================

STRATEGY_ID = "xau_ema_rsi_atr_scalper"

STRATEGY_NAME = "XAU EMA + RSI + ATR Scalper"

ALLOWED_PLANS = (
    "basic",
    "pro",
)

SUPPORTED_SYMBOLS = (
    "XAUUSD",
)

SUPPORTED_TIMEFRAMES = (
    "M1",
    "M5",
)


# ============================================================
# INDICATORS
# ============================================================

def ema(
    series: pd.Series,
    length: int,
) -> pd.Series:

    return series.ewm(
        span=length,
        adjust=False,
    ).mean()


def rsi(
    series: pd.Series,
    length: int = 14,
) -> pd.Series:

    delta = series.diff()

    gain = delta.clip(
        lower=0
    )

    loss = -delta.clip(
        upper=0
    )

    avg_gain = gain.ewm(
        alpha=1 / length,
        adjust=False,
    ).mean()

    avg_loss = loss.ewm(
        alpha=1 / length,
        adjust=False,
    ).mean()

    rs = (
        avg_gain
        / avg_loss.replace(
            0,
            np.nan,
        )
    )

    return (
        100
        - (
            100
            / (
                1 + rs
            )
        )
    )


def atr(
    df: pd.DataFrame,
    length: int = 14,
) -> pd.Series:

    high = df["high"]
    low = df["low"]
    close = df["close"]

    prev_close = close.shift(
        1
    )

    tr = pd.concat(
        [
            high - low,
            (
                high
                - prev_close
            ).abs(),
            (
                low
                - prev_close
            ).abs(),
        ],
        axis=1,
    ).max(
        axis=1
    )

    return tr.ewm(
        alpha=1 / length,
        adjust=False,
    ).mean()


# ============================================================
# DATA VALIDATION
# ============================================================

def validate_ohlc(
    df: pd.DataFrame,
) -> None:

    required = {
        "open",
        "high",
        "low",
        "close",
    }

    missing = (
        required
        - set(
            df.columns
        )
    )

    if missing:

        raise ValueError(
            "Missing OHLC columns: "
            + ", ".join(
                sorted(
                    missing
                )
            )
        )

    if df.empty:

        raise ValueError(
            "OHLC dataframe is empty."
        )


# ============================================================
# SIGNAL ENGINE
# ============================================================

def build_signals(
    df: pd.DataFrame,
    ema_fast: int = 9,
    ema_slow: int = 21,
    rsi_len: int = 14,
    atr_len: int = 14,
    rsi_long_zone: tuple = (
        50,
        70,
    ),
    rsi_short_zone: tuple = (
        30,
        50,
    ),
    min_atr_pct: float = 0.0003,
    exclude_off_session: bool = True,
) -> pd.DataFrame:
    """
    signal:
         1 = LONG
        -1 = SHORT
         0 = FLAT

    Intended timeframe:
        M1 or M5

    Required columns:
        open
        high
        low
        close
    """

    validate_ohlc(
        df
    )

    out = df.copy()

    out["ema_fast"] = ema(
        out["close"],
        ema_fast,
    )

    out["ema_slow"] = ema(
        out["close"],
        ema_slow,
    )

    out["rsi"] = rsi(
        out["close"],
        rsi_len,
    )

    out["atr"] = atr(
        out,
        atr_len,
    )

    out["atr_pct"] = (
        out["atr"]
        / out["close"]
    )

    # --------------------------------------------------------
    # TREND
    # --------------------------------------------------------

    uptrend = (
        out["ema_fast"]
        > out["ema_slow"]
    )

    downtrend = (
        out["ema_fast"]
        < out["ema_slow"]
    )

    # --------------------------------------------------------
    # MOMENTUM
    # --------------------------------------------------------

    rsi_ok_long = (
        out["rsi"]
        .between(
            *rsi_long_zone
        )
    )

    rsi_ok_short = (
        out["rsi"]
        .between(
            *rsi_short_zone
        )
    )

    # --------------------------------------------------------
    # VOLATILITY FILTER
    # --------------------------------------------------------

    vol_ok = (
        out["atr_pct"]
        > min_atr_pct
    )

    # --------------------------------------------------------
    # SESSION / LIQUIDITY FILTER
    #
    # Scalping guides consistently flag thin, low-volume hours
    # as the source of bad fills and choppy false signals - not
    # a specific "wrong hour", just the dead window between the
    # Sydney/Tokyo close and the London open. session_of() is
    # the same DST-aware classifier the regime router uses.
    # --------------------------------------------------------

    if exclude_off_session:

        # session_of() does DST-aware timezone conversions - cheap once,
        # but the backtester re-calls build_signals() on an ever-growing
        # window every single bar, so a naive per-row .map() turns into
        # O(n^2) of that work. Classifying per HOUR (session never
        # changes within an hour) and caching each hour's result cuts
        # that back down to effectively O(n).
        hours = out.index.floor("h")

        session_labels = hours.map(_cached_session_of)

        session_ok = pd.Series(
            session_labels != "off_session",
            index=out.index,
        )

    else:

        session_ok = pd.Series(
            True,
            index=out.index,
        )

    # --------------------------------------------------------
    # SIGNALS
    # --------------------------------------------------------

    long_signal = (
        uptrend
        & rsi_ok_long
        & vol_ok
        & session_ok
    )

    short_signal = (
        downtrend
        & rsi_ok_short
        & vol_ok
        & session_ok
    )

    raw_signal = pd.Series(
        0,
        index=out.index,
        dtype=int,
    )

    raw_signal.loc[
        long_signal
    ] = 1

    raw_signal.loc[
        short_signal
    ] = -1

    # Trade only when the signal FIRST appears.
    #
    # This prevents:
    # LONG LONG LONG LONG
    # from opening multiple positions.
    #
    # Example:
    # 0 -> 1 = signal
    # 1 -> 1 = no new signal
    # 1 -> 0 = flat
    # 0 -> 1 = new signal

    out["signal"] = (
        raw_signal.where(
            raw_signal
            != raw_signal.shift(
                1
            ),
            0,
        )
        .fillna(
            0
        )
        .astype(
            int
        )
    )

    return out


# ============================================================
# BACKTEST ENGINE
# ============================================================

def backtest(
    df: pd.DataFrame,
    sl_atr_mult: float = 1.0,
    tp_atr_mult: float = 1.5,
    spread: float = 0.20,
    max_bars_in_trade: int = 60,
    ema_fast: int = 9,
    ema_slow: int = 21,
    rsi_len: int = 14,
    atr_len: int = 14,
    min_atr_pct: float = 0.0003,
    exclude_off_session: bool = True,
) -> dict[str, Any]:
    """
    Bar-by-bar backtest.

    One position at a time.
    No pyramiding.

    IMPORTANT:
    spread is XAUUSD price movement,
    NOT account loss.

    This is research/backtest logic.
    It does NOT place MT5 orders.
    """

    if sl_atr_mult <= 0:

        raise ValueError(
            "sl_atr_mult must be > 0"
        )

    if tp_atr_mult <= 0:

        raise ValueError(
            "tp_atr_mult must be > 0"
        )

    if spread < 0:

        raise ValueError(
            "spread cannot be negative"
        )

    if max_bars_in_trade <= 0:

        raise ValueError(
            "max_bars_in_trade must be > 0"
        )

    sig_df = build_signals(
        df,
        ema_fast=ema_fast,
        ema_slow=ema_slow,
        rsi_len=rsi_len,
        atr_len=atr_len,
        min_atr_pct=min_atr_pct,
        exclude_off_session=exclude_off_session,
    )

    trades = []

    i = 0
    n = len(
        sig_df
    )

    while i < n:

        row = sig_df.iloc[
            i
        ]

        signal = int(
            row["signal"]
        )

        if (
            signal == 0
            or pd.isna(
                row["atr"]
            )
        ):

            i += 1
            continue

        direction = signal

        atr_value = float(
            row["atr"]
        )

        close_price = float(
            row["close"]
        )

        # ----------------------------------------------------
        # ENTRY
        # ----------------------------------------------------

        if direction == 1:

            entry_price = (
                close_price
                + spread / 2
            )

        else:

            entry_price = (
                close_price
                - spread / 2
            )

        stop = (
            entry_price
            - direction
            * sl_atr_mult
            * atr_value
        )

        target = (
            entry_price
            + direction
            * tp_atr_mult
            * atr_value
        )

        outcome = None
        exit_price = None

        bars_held = 0

        # ----------------------------------------------------
        # WALK FORWARD
        # ----------------------------------------------------

        max_index = min(
            i
            + 1
            + max_bars_in_trade,
            n,
        )

        for j in range(
            i + 1,
            max_index,
        ):

            bar = sig_df.iloc[
                j
            ]

            bars_held += 1

            high = float(
                bar["high"]
            )

            low = float(
                bar["low"]
            )

            if direction == 1:

                hit_stop = (
                    low
                    <= stop
                )

                hit_target = (
                    high
                    >= target
                )

            else:

                hit_stop = (
                    high
                    >= stop
                )

                hit_target = (
                    low
                    <= target
                )

            # ------------------------------------------------
            # CONSERVATIVE SAME-BAR RULE
            # ------------------------------------------------

            if (
                hit_stop
                and hit_target
            ):

                outcome = "loss"

                exit_price = stop

                break

            if hit_stop:

                outcome = "loss"

                exit_price = stop

                break

            if hit_target:

                outcome = "win"

                exit_price = target

                break

        # ----------------------------------------------------
        # TIMEOUT EXIT
        # ----------------------------------------------------

        if outcome is None:

            timeout_index = min(
                i
                + max_bars_in_trade,
                n - 1,
            )

            exit_price = float(
                sig_df.iloc[
                    timeout_index
                ]["close"]
            )

            pnl_check = (
                exit_price
                - entry_price
            ) * direction

            outcome = (
                "win"
                if pnl_check > 0
                else "loss"
            )

        pnl = (
            exit_price
            - entry_price
        ) * direction

        risk_distance = (
            sl_atr_mult
            * atr_value
        )

        r_multiple = (
            pnl
            / risk_distance
        )

        trades.append(
            {
                "entry_time": (
                    sig_df.index[
                        i
                    ]
                ),
                "direction": (
                    "long"
                    if direction == 1
                    else "short"
                ),
                "entry": (
                    entry_price
                ),
                "stop": stop,
                "target": target,
                "exit": (
                    exit_price
                ),
                "outcome": (
                    outcome
                ),
                "pnl": pnl,
                "r_multiple": (
                    r_multiple
                ),
                "atr": (
                    atr_value
                ),
                "bars_held": (
                    bars_held
                ),
            }
        )

        i += (
            bars_held
            + 1
        )

    trade_log = pd.DataFrame(
        trades
    )

    if trade_log.empty:

        return {
            "strategy_id": STRATEGY_ID,
            "num_trades": 0,
            "win_rate": 0.0,
            "profit_factor": None,
            "avg_r_multiple": 0.0,
            "total_pnl": 0.0,
            "trade_log": trade_log,
            "message": (
                "No trades generated."
            ),
        }

    wins = trade_log[
        trade_log[
            "outcome"
        ]
        == "win"
    ]

    losses = trade_log[
        trade_log[
            "outcome"
        ]
        == "loss"
    ]

    win_rate = (
        len(
            wins
        )
        / len(
            trade_log
        )
    )

    gross_profit = (
        wins[
            "pnl"
        ].sum()
    )

    gross_loss = -(
        losses[
            "pnl"
        ].sum()
    )

    if gross_loss > 0:

        profit_factor = (
            gross_profit
            / gross_loss
        )

    else:

        profit_factor = (
            np.nan
        )

    return {
        "strategy_id": (
            STRATEGY_ID
        ),
        "num_trades": (
            len(
                trade_log
            )
        ),
        "win_rate": round(
            win_rate * 100,
            2,
        ),
        "profit_factor": (
            round(
                profit_factor,
                2,
            )
            if not np.isnan(
                profit_factor
            )
            else None
        ),
        "avg_r_multiple": round(
            trade_log[
                "r_multiple"
            ].mean(),
            3,
        ),
        "total_pnl": round(
            trade_log[
                "pnl"
            ].sum(),
            2,
        ),
        "trade_log": (
            trade_log
        ),
    }
