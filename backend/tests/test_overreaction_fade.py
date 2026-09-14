import numpy as np
import pandas as pd

from ai_trading_engine.strategies.base import Direction
from ai_trading_engine.strategies.overreaction_fade import FxOverreactionFade

WOBBLE = 0.0004  # flat market: ~0.0016 daily range, so the 1.5x ADR threshold is ~0.0024


def _flat_series(bars: int, price: float = 1.1000) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    close = pd.Series(price + rng.uniform(-WOBBLE, WOBBLE, bars))
    index = pd.date_range("2026-01-05", periods=bars, freq="h", tz="UTC")
    return pd.DataFrame(
        {"open": close.values, "high": (close + WOBBLE).values,
         "low": (close - WOBBLE).values, "close": close.values},
        index=index,
    )


def _append_bar(df: pd.DataFrame, move: float, wick: float = 0.0001) -> pd.DataFrame:
    last = float(df["close"].iloc[-1])
    close = last + move
    high = max(last, close) + wick
    low = min(last, close) - wick
    row = pd.DataFrame(
        {"open": [last], "high": [high], "low": [low], "close": [close]},
        index=[df.index[-1] + pd.Timedelta(hours=1)],
    )
    return pd.concat([df, row])


def _drift_then_spike(direction: int, spike: float = 0.0025, wick: float = 0.0001) -> pd.DataFrame:
    # Five small bars keep the day move under the threshold, then one big
    # bar crosses it - so the crossing happens exactly on the last bar.
    df = _flat_series(300)
    for _ in range(5):
        df = _append_bar(df, direction * 0.0001)
    return _append_bar(df, direction * spike, wick=wick)


def test_no_signal_in_a_quiet_market():
    assert FxOverreactionFade().generate_signal(_flat_series(320), "EURUSD") is None


def test_extreme_up_move_closing_at_its_high_is_faded_short():
    df = _drift_then_spike(+1)

    signal = FxOverreactionFade().generate_signal(df, "EURUSD")

    assert signal is not None
    assert signal.direction is Direction.SHORT
    price = float(df["close"].iloc[-1])
    assert signal.stop_loss > price > signal.take_profit
    assert signal.stop_loss > float(df["high"].iloc[-24:].max())
    assert signal.risk_reward == 2.0
    assert signal.meta["move_over_adr"] >= 1.5


def test_extreme_down_move_closing_at_its_low_is_faded_long():
    df = _drift_then_spike(-1)

    signal = FxOverreactionFade().generate_signal(df, "EURUSD")

    assert signal is not None
    assert signal.direction is Direction.LONG
    price = float(df["close"].iloc[-1])
    assert signal.stop_loss < price < signal.take_profit
    assert signal.stop_loss < float(df["low"].iloc[-24:].min())


def test_only_the_first_bar_over_the_threshold_signals():
    strategy = FxOverreactionFade()
    df = _drift_then_spike(+1)
    assert strategy.generate_signal(df, "EURUSD") is not None

    # The next bar extends the move: still extreme, still at its high, but
    # the threshold was already crossed on the previous bar.
    df = _append_bar(df, +0.0003)
    assert strategy.generate_signal(df, "EURUSD") is None


def test_a_move_that_already_reversed_is_not_faded():
    # Same crossing bar, but it closes 0.0010 below its high - far beyond
    # the 0.25 x ATR freshness tolerance - so the overreaction is already
    # unwinding and there is nothing left to fade.
    df = _drift_then_spike(+1, wick=0.0010)

    assert FxOverreactionFade().generate_signal(df, "EURUSD") is None


def test_fits_inside_the_runner_window():
    assert FxOverreactionFade.min_bars_required <= 320
