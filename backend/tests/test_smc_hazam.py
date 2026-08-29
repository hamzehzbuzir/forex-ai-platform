"""Real tests for smc_hazam's _confirmed_structure() - the one piece
of this strategy that's genuinely new logic (not reused from gold_1):
an impulsive break only counts as valid structure once a LATER candle
sweeps the origin candle's opposite wick (the "Inducement" mechanic,
verified directly against the source course's own drawn chart - see
smc_hazam.py's module docstring). These tests exist specifically to
pin down that this confirmation requirement is real and not a no-op."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.strategies.smc_hazam import SMCHazamCandle


def _candles(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=len(rows), freq="4h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def _strategy(**overrides) -> SMCHazamCandle:
    defaults = dict(atr_period=2, impulse_atr_mult=1.5)
    defaults.update(overrides)
    return SMCHazamCandle(**defaults)


# Bars 0-3: flat filler (range=2 each) so ATR settles near ~2.
# Bar 4: impulsive up-break (range=9, close=108 > recent high 101).
#        Origin candle is bar 3 (low=99, high=101).
_FILLER = [(100, 101, 99, 100)] * 4
_IMPULSE_UP = [(100, 109, 100, 108)]


def test_unconfirmed_impulsive_break_is_not_valid_structure():
    # No later candle ever sweeps below the origin candle's low (99) -
    # the break happened, but nothing "induced" it. Per the course's
    # own rule, this must NOT count as confirmed structure yet.
    rows = _FILLER + _IMPULSE_UP + [
        (108, 109, 107, 108),   # bar 5: continuation, no sweep
        (108, 110, 99.5, 109),  # bar 6: low=99.5, still above origin low 99
    ]
    df = _candles(rows)
    strategy = _strategy()

    assert strategy._confirmed_structure(df) is None


def test_inducement_sweep_confirms_the_break():
    # Same setup, but bar 6's low (98) sweeps below the origin
    # candle's low (99) - this is the exact confirmation trigger.
    rows = _FILLER + _IMPULSE_UP + [
        (108, 109, 107, 108),  # bar 5: no sweep yet
        (108, 109, 98, 100),   # bar 6: low=98 < origin low 99 -> confirms
    ]
    df = _candles(rows)
    strategy = _strategy()

    result = strategy._confirmed_structure(df)

    assert result is not None
    direction, zone_low, zone_high, bars_since = result
    assert direction == "up"
    assert zone_low == 99      # origin candle (bar 3) low
    assert zone_high == 101    # origin candle (bar 3) high
    assert bars_since == 2     # confirmed 2 bars after the impulse (bar 4 -> bar 6)


def test_sweep_before_the_break_does_not_confirm_it():
    # A candle with a low below 99 exists, but it comes BEFORE the
    # impulsive break, not after - inducement must be a LATER sweep of
    # the break's own origin candle, not any low point anywhere in
    # history. Structure must stay unconfirmed here.
    rows = [
        (100, 101, 99, 100), (100, 101, 90, 100),  # bar 1: low=90, but this is before the break
        (100, 101, 99, 100), (100, 101, 99, 100),
    ] + _IMPULSE_UP + [
        (108, 109, 107, 108),
        (108, 109, 100.5, 109),  # bar 6: no sweep below origin low (99)
    ]
    df = _candles(rows)
    strategy = _strategy()

    assert strategy._confirmed_structure(df) is None


def test_symmetric_down_break_requires_high_side_sweep():
    rows = [(100, 101, 99, 100)] * 4 + [
        (100, 100, 91, 92),      # bar 4: impulsive down-break (range=9, close=92 < recent low 99)
        (92, 93, 91, 92),        # bar 5: no sweep yet
        (92, 102, 91, 93),       # bar 6: high=102 > origin (bar 3) high 101 -> confirms
    ]
    df = _candles(rows)
    strategy = _strategy()

    result = strategy._confirmed_structure(df)

    assert result is not None
    direction, zone_low, zone_high, bars_since = result
    assert direction == "down"
    assert zone_low == 99
    assert zone_high == 101


def test_zone_cooldown_blocks_a_second_signal_within_the_window():
    # Diagnosed 2026-08-26 from real XAUUSD trade data: 315 trades came
    # from only 28 unique zones, with 61% of same-zone repeats landing
    # within 30 minutes of the previous one - this pins down that the
    # cooldown actually blocks a same-zone re-signal within its window.
    strategy = _strategy(zone_cooldown_minutes=20.0)
    t0 = pd.Timestamp("2026-01-01T00:00:00Z")

    first = strategy._zone_on_cooldown(99.0, 101.0, "up", t0)
    immediate_retry = strategy._zone_on_cooldown(99.0, 101.0, "up", t0 + pd.Timedelta(minutes=5))
    after_window = strategy._zone_on_cooldown(99.0, 101.0, "up", t0 + pd.Timedelta(minutes=25))

    assert first is False        # first signal on a fresh zone is never on cooldown
    assert immediate_retry is True   # 5 min later, still within the 20 min window
    assert after_window is False     # 25 min later (after_window's own check), window has elapsed


def test_zone_cooldown_is_independent_per_direction_and_zone():
    strategy = _strategy(zone_cooldown_minutes=20.0)
    t0 = pd.Timestamp("2026-01-01T00:00:00Z")

    strategy._zone_on_cooldown(99.0, 101.0, "up", t0)

    different_direction = strategy._zone_on_cooldown(99.0, 101.0, "down", t0 + pd.Timedelta(minutes=1))
    different_zone = strategy._zone_on_cooldown(200.0, 201.0, "up", t0 + pd.Timedelta(minutes=1))

    assert different_direction is False
    assert different_zone is False
