from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.ai import multi_timeframe_cascade as cascade
from app.schemas.ai_analysis import Candle


def _dummy_candle() -> Candle:
    return Candle(timestamp=datetime(2026, 1, 1, tzinfo=UTC), open=1.1, high=1.1, low=1.1, close=1.1)


def _rig(monkeypatch, scores_by_timeframe: dict[str, float]) -> dict[str, list[Candle]]:
    """Build a candles_by_timeframe dict and monkeypatch light_trend_score so
    each timeframe's candle list deterministically maps to the given score,
    independent of the real indicator math (covered separately).
    """
    lookup: dict[int, float] = {}
    candles_by_timeframe: dict[str, list[Candle]] = {}
    for timeframe, score in scores_by_timeframe.items():
        candles = [_dummy_candle()]
        candles_by_timeframe[timeframe] = candles
        lookup[id(candles)] = score

    monkeypatch.setattr(cascade, "light_trend_score", lambda candles: lookup[id(candles)])
    return candles_by_timeframe


def test_full_bullish_cascade_agreement_yields_high_confidence_buy(monkeypatch):
    candles = _rig(monkeypatch, {"D1": 0.6, "H4": 0.5, "H1": 0.4, "M15": 0.3, "M5": 0.5})

    result = cascade.score_cascade(candles, entry_timeframe="M5")

    assert result.direction == "BUY"
    assert result.blocking_timeframe is None
    assert result.confidence > 0.8
    assert len(result.role_scores) == 5


def test_higher_timeframe_opposition_blocks_the_trade(monkeypatch):
    candles = _rig(monkeypatch, {"D1": 0.6, "H4": -0.5, "H1": 0.4, "M5": 0.5})

    result = cascade.score_cascade(candles, entry_timeframe="M5")

    assert result.direction == "NONE"
    assert result.blocking_timeframe == "H4"
    assert "opposes" in result.reasons[0]


def test_missing_higher_timeframes_do_not_block():
    result = cascade.score_cascade({}, entry_timeframe="M5")
    assert result.direction == "NONE"
    assert "no usable M5 candles" in result.reasons[0]


def test_neutral_higher_timeframe_does_not_block_but_lowers_confidence(monkeypatch):
    candles_agree = _rig(monkeypatch, {"H4": 0.5, "M5": 0.5})
    confident = cascade.score_cascade(candles_agree, entry_timeframe="M5")

    candles_neutral = _rig(monkeypatch, {"H4": 0.05, "M5": 0.5})
    neutral = cascade.score_cascade(candles_neutral, entry_timeframe="M5")

    assert confident.direction == "BUY"
    assert neutral.direction == "BUY"
    assert neutral.blocking_timeframe is None
    assert neutral.confidence < confident.confidence


def test_entry_score_inside_neutral_band_yields_no_direction(monkeypatch):
    candles = _rig(monkeypatch, {"M5": 0.05})

    result = cascade.score_cascade(candles, entry_timeframe="M5")

    assert result.direction == "NONE"
    assert result.blocking_timeframe is None
    assert "neutral band" in result.reasons[0]


def test_bearish_cascade_is_symmetric(monkeypatch):
    candles = _rig(monkeypatch, {"D1": -0.6, "H4": -0.5, "M5": -0.5})

    result = cascade.score_cascade(candles, entry_timeframe="M5")

    assert result.direction == "SELL"
    assert result.blocking_timeframe is None


def test_unsupported_entry_timeframe_raises():
    with pytest.raises(ValueError, match="Unsupported entry timeframe"):
        cascade.score_cascade({}, entry_timeframe="W1")


def test_lower_timeframes_never_gate_a_higher_entry(monkeypatch):
    """M5 setup noise below the entry timeframe must never block a D1 entry."""
    candles = _rig(monkeypatch, {"D1": 0.5, "M5": -0.9})

    result = cascade.score_cascade(candles, entry_timeframe="D1")

    assert result.direction == "BUY"
    assert result.blocking_timeframe is None
    # M5 is still scored for reporting, it just never participates in the
    # gate for an entry timeframe above it in the cascade.
    assert "M5" in result.role_scores
    assert not any("M5" in reason for reason in result.reasons)
