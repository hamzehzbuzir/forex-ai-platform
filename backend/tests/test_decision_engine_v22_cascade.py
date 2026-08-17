from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.ai import decision_engine_v22 as engine
from app.ai.decision_engine_v22 import analyze_market_v22
from app.ai.multi_timeframe_cascade import CascadeResult
from app.schemas.ai_analysis import AIAnalysisRequest, Candle


def _synthetic_candles(n: int = 200, seed: int = 7, drift: float = 0.00003) -> list[Candle]:
    rng = np.random.default_rng(seed)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    price = 1.1000
    candles: list[Candle] = []
    for i in range(n):
        change = rng.normal(drift, 0.0006)
        open_ = price
        close = max(0.0001, price * (1 + change))
        high = max(open_, close) * (1 + abs(rng.normal(0, 0.0003)))
        low = min(open_, close) * (1 - abs(rng.normal(0, 0.0003)))
        candles.append(
            Candle(
                timestamp=start + timedelta(hours=i),
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=100.0,
            )
        )
        price = close
    return candles


def _payload(timeframe: str = "H1", **overrides) -> AIAnalysisRequest:
    defaults = dict(
        symbol="EURUSD",
        timeframe=timeframe,
        candles=_synthetic_candles(),
        minimum_confidence=50.0,
    )
    defaults.update(overrides)
    return AIAnalysisRequest(**defaults)


def test_cascade_fields_are_populated_for_a_supported_entry_timeframe():
    result = analyze_market_v22(_payload(timeframe="H1"))

    assert result.cascade_direction in {"BUY", "SELL", "NONE"}
    assert 0.0 <= result.cascade_confidence <= 1.0
    assert any("Cascade" in reason for reason in result.reasons)


def test_cascade_gracefully_skips_an_unsupported_entry_timeframe():
    # M30 is a valid AIAnalysisRequest timeframe but not part of the
    # D1/H4/H1/M15/M5 cascade - it must degrade cleanly, not raise.
    result = analyze_market_v22(_payload(timeframe="M30"))

    assert result.cascade_direction == "NONE"
    assert result.cascade_blocking_timeframe is None
    assert any("not a supported cascade" in reason for reason in result.cascade_reasons)


def test_cascade_never_affects_the_primary_decision(monkeypatch):
    """The cascade is observation-only: forcing it to report the opposite
    of whatever it naturally computed must not change decision,
    threshold_passed, or allowed_to_trade.
    """
    payload = _payload(timeframe="H1")
    baseline = analyze_market_v22(payload)

    forced = CascadeResult(
        direction="SELL" if baseline.candidate_direction != "SELL" else "BUY",
        confidence=0.99,
        role_scores={},
        blocking_timeframe=None,
        reasons=["forced for test"],
    )
    monkeypatch.setattr(engine, "_cascade_result", lambda _payload: forced)

    with_forced_cascade = analyze_market_v22(payload)

    assert with_forced_cascade.decision == baseline.decision
    assert with_forced_cascade.threshold_passed == baseline.threshold_passed
    assert with_forced_cascade.allowed_to_trade is False
    assert baseline.allowed_to_trade is False
    assert with_forced_cascade.confidence == baseline.confidence
    assert with_forced_cascade.cascade_direction == forced.direction


def test_cascade_appears_in_learning_snapshot():
    result = analyze_market_v22(_payload(timeframe="H1"))

    snapshot = result.learning_snapshot
    assert "cascade_direction" in snapshot
    assert "cascade_confidence" in snapshot
    assert "cascade_role_scores" in snapshot
    assert snapshot["cascade_direction"] == result.cascade_direction


@pytest.mark.parametrize("timeframe", ["D1", "H4", "H1", "M15", "M5"])
def test_cascade_runs_without_error_on_every_supported_timeframe(timeframe):
    result = analyze_market_v22(_payload(timeframe=timeframe))
    assert result.cascade_direction in {"BUY", "SELL", "NONE"}
