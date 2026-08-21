from __future__ import annotations

import pandas as pd
import pytest

from app.services import mt5_demo_trade_management as tm


def _uptrend_then_selloff_candles(n_up: int = 60, n_down: int = 10) -> pd.DataFrame:
    """A steady uptrend followed by a sharp multi-bar decline - breaks the
    recent swing low AND drags RSI down, so both legs of the swing-break
    trigger should agree."""
    up_closes = [100.0 + i * 0.5 for i in range(n_up)]
    last = up_closes[-1]
    down_closes = [last - (i + 1) * 3.0 for i in range(n_down)]
    closes = up_closes + down_closes
    opens = [closes[0]] + closes[:-1]
    highs = [max(o, c) + 0.2 for o, c in zip(opens, closes)]
    lows = [min(o, c) - 0.2 for o, c in zip(opens, closes)]
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes})


def _quiet_candles(n: int = 60) -> tuple[list[float], list[float]]:
    path = [100.0]
    for i in range(n - 1):
        path.append(path[-1] + (0.05 if i % 2 == 0 else -0.03))
    opens = [path[0]] + path[:-1]
    return path, opens


def _quiet_then_wide_wick_spike_candles() -> pd.DataFrame:
    """A quiet range followed by one wide-wick candle whose CLOSE barely
    moves - a volatility spike without a real directional break, so only
    the spike trigger (not the swing-break one) should fire."""
    path, opens = _quiet_candles()
    highs = [max(o, c) + 0.15 for o, c in zip(opens, path)]
    lows = [min(o, c) - 0.15 for o, c in zip(opens, path)]

    big_open = path[-1]
    big_close = big_open - 0.3
    path.append(big_close)
    opens.append(big_open)
    highs.append(big_open + 2.0)
    lows.append(big_open - 2.0)

    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": path})


def _quiet_candles_df(n: int = 60) -> pd.DataFrame:
    path, opens = _quiet_candles(n)
    highs = [max(o, c) + 0.15 for o, c in zip(opens, path)]
    lows = [min(o, c) - 0.15 for o, c in zip(opens, path)]
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": path})


def _mirror(df: pd.DataFrame, pivot: float = 200.0) -> pd.DataFrame:
    """Flip a candle series upside down around `pivot`, for building SELL
    (short-position) test cases out of the BUY-oriented builders above."""
    return pd.DataFrame({
        "open": [2 * pivot - v for v in df["open"]],
        "high": [2 * pivot - v for v in df["low"]],
        "low": [2 * pivot - v for v in df["high"]],
        "close": [2 * pivot - v for v in df["close"]],
    })


def test_swing_break_confirmed_by_rsi_flags_reversal_for_a_long():
    candles = _uptrend_then_selloff_candles()
    assert tm.market_reversal_reason(side="BUY", candles=candles) == (
        "REVERSAL_SWING_BREAK_RSI_CONFIRMED"
    )


def test_swing_break_confirmed_by_rsi_flags_reversal_for_a_short():
    # Mirroring a bullish breakout+RSI-strength move should trip the SELL
    # side of the same check.
    candles = _mirror(_uptrend_then_selloff_candles())
    assert tm.market_reversal_reason(side="SELL", candles=candles) == (
        "REVERSAL_SWING_BREAK_RSI_CONFIRMED"
    )


def test_wide_wick_spike_without_a_real_break_flags_volatility_reversal():
    candles = _quiet_then_wide_wick_spike_candles()
    assert tm.market_reversal_reason(side="BUY", candles=candles) == (
        "REVERSAL_VOLATILITY_SPIKE"
    )


def test_wide_wick_spike_in_the_wrong_direction_does_not_flag_a_short():
    # The BUY-oriented spike candle closes DOWN - not a reversal signal
    # against a SELL (short) position, which needs an UP close to count.
    candles = _quiet_then_wide_wick_spike_candles()
    assert tm.market_reversal_reason(side="SELL", candles=candles) is None


def test_quiet_market_with_no_break_or_spike_reports_no_reversal():
    candles = _quiet_candles_df()
    assert tm.market_reversal_reason(side="BUY", candles=candles) is None
    assert tm.market_reversal_reason(side="SELL", candles=candles) is None


def test_insufficient_candle_history_reports_no_reversal_rather_than_erroring():
    candles = _quiet_candles_df(n=10)
    assert tm.market_reversal_reason(side="BUY", candles=candles) is None


def test_rejects_unknown_side():
    candles = _quiet_candles_df()
    with pytest.raises(tm.MT5DemoTradeManagementError):
        tm.market_reversal_reason(side="HOLD", candles=candles)
