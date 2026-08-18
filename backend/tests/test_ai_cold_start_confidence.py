"""Tests for observation-only cold-start confidence.

These lock in two things: the arithmetic matches
DecisionEngine._score_confidence's no-model branch, and small samples
cannot swing the score to extremes.
"""

import pytest

from app.services.ai_cold_start_confidence import (
    PRIOR_WIN_RATE,
    StrategyRegimePerformance,
    cold_start_confidence,
    selector_score,
)


def performance(trades: int, wins: int) -> StrategyRegimePerformance:
    return StrategyRegimePerformance(
        strategy="demo_strategy",
        regime="trending",
        trades=trades,
        wins=wins,
    )


@pytest.mark.parametrize("raw_score", [0.0, 0.4, 0.6, 0.8, 1.0])
def test_no_history_matches_documented_cold_start_formula(raw_score):
    # With no history the selector returns the 0.50 prior, so the blend
    # collapses to 0.5 * raw + 0.25.
    result = cold_start_confidence(
        strategy_raw_score=raw_score,
        strategy="demo_strategy",
        regime="trending",
        history={},
    )

    assert result is not None
    assert result["final_confidence"] == pytest.approx(
        0.5 * raw_score + 0.25, abs=1e-4
    )
    assert result["history_trades"] == 0


def test_unscoreable_signal_returns_none_rather_than_a_fake_number():
    # "Could not score" must stay distinguishable from "scored low".
    assert (
        cold_start_confidence(
            strategy_raw_score=None,
            strategy="demo_strategy",
            regime="trending",
            history={},
        )
        is None
    )


@pytest.mark.parametrize(
    ("trades", "wins"),
    [(2, 2), (2, 0), (1, 1), (3, 0)],
)
def test_small_samples_stay_near_the_prior(trades, wins):
    score = performance(trades, wins).smoothed_score

    # A 2-trade sample must not produce a 0.0 or 1.0 conviction.
    assert 0.40 < score < 0.60


def test_large_sample_approaches_the_true_win_rate():
    score = performance(400, 280).smoothed_score
    assert score == pytest.approx(0.70, abs=0.02)


@pytest.mark.parametrize("raw_score", [0.0, 0.5, 1.0])
@pytest.mark.parametrize(
    ("trades", "wins"),
    [(0, 0), (400, 400), (400, 0)],
)
def test_confidence_is_always_bounded(raw_score, trades, wins):
    history = {
        ("demo_strategy", "trending"): performance(trades, wins)
    }

    result = cold_start_confidence(
        strategy_raw_score=raw_score,
        strategy="demo_strategy",
        regime="trending",
        history=history,
    )

    assert result is not None
    assert 0.0 <= result["final_confidence"] <= 1.0
    assert 0.0 <= result["model_confidence"] <= 1.0


def test_out_of_range_raw_score_is_clamped_not_propagated():
    result = cold_start_confidence(
        strategy_raw_score=5.0,
        strategy="demo_strategy",
        regime="trending",
        history={},
    )

    assert result is not None
    assert result["final_confidence"] <= 1.0


def test_unknown_strategy_regime_falls_back_to_prior():
    history = {
        ("other_strategy", "ranging"): performance(50, 40)
    }

    assert selector_score(
        history,
        strategy="demo_strategy",
        regime="trending",
    ) == pytest.approx(PRIOR_WIN_RATE)


def test_result_is_flagged_as_observation_only():
    result = cold_start_confidence(
        strategy_raw_score=0.8,
        strategy="demo_strategy",
        regime="trending",
        history={},
    )

    assert result is not None
    # Guards against this quietly becoming a gate later without the
    # change being deliberate.
    assert result["observed_only"] is True
