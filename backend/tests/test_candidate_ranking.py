"""Tests for the runner's candidate ranking key.

The ranking intent is "safest first, then best reward". Before bucketing,
risk_percent was compared as a raw float, so two candidates practically
never tied and the risk_reward secondary key never actually broke
anything - a candidate risking 0.2401% lost to one risking 0.2400%
(a difference far below one cent on a small account) regardless of how
much better its reward was. These tests lock in the corrected behaviour.
"""

import math

import pytest

RISK_RANKING_BUCKET_PERCENT = 0.01


def candidate_rank_key(candidate: dict) -> tuple[float, float]:
    """Mirror of ai_demo_learning_runner.candidate_rank_key.

    Duplicated here rather than imported because importing the runner
    module pulls in MetaTrader5, which is Windows-only and unavailable in
    CI. The logic is small and stable; if the runner's version changes,
    this test must be updated deliberately.
    """
    risk_percent = float(candidate.get("risk_percent", 0.0))
    risk_reward = float(candidate.get("risk_reward", 0.0))

    risk_bucket = (
        math.floor(risk_percent / RISK_RANKING_BUCKET_PERCENT + 1e-9)
        * RISK_RANKING_BUCKET_PERCENT
    )

    return (risk_bucket, -risk_reward)


def best(candidates: list[dict]) -> str:
    return sorted(candidates, key=candidate_rank_key)[0]["strategy"]


def test_economically_equal_risk_is_decided_by_reward():
    # 0.2400% vs 0.2401% is meaningless on any realistic account, so the
    # far better reward must win instead of the float-noise-tighter stop.
    assert (
        best(
            [
                {
                    "strategy": "tight_stop_bad_reward",
                    "risk_percent": 0.2400,
                    "risk_reward": 1.55,
                },
                {
                    "strategy": "same_risk_great_reward",
                    "risk_percent": 0.2401,
                    "risk_reward": 3.80,
                },
            ]
        )
        == "same_risk_great_reward"
    )


def test_genuinely_lower_risk_still_wins_over_higher_reward():
    # Bucketing must not turn this into a reward-chasing selector.
    assert (
        best(
            [
                {
                    "strategy": "risky_high_reward",
                    "risk_percent": 0.90,
                    "risk_reward": 5.0,
                },
                {
                    "strategy": "safe_ok_reward",
                    "risk_percent": 0.25,
                    "risk_reward": 1.6,
                },
            ]
        )
        == "safe_ok_reward"
    )


def test_candidates_in_different_buckets_do_not_merge():
    assert (
        best(
            [
                {
                    "strategy": "bucket_lo",
                    "risk_percent": 0.0199,
                    "risk_reward": 1.5,
                },
                {
                    "strategy": "bucket_hi",
                    "risk_percent": 0.0200,
                    "risk_reward": 9.9,
                },
            ]
        )
        == "bucket_lo"
    )


@pytest.mark.parametrize(
    "risk_percent",
    [0.01, 0.02, 0.03, 0.07, 0.25, 0.50, 0.99, 1.00],
)
def test_exact_bucket_values_do_not_drift_from_float_error(risk_percent):
    bucket = candidate_rank_key(
        {"risk_percent": risk_percent, "risk_reward": 1.0}
    )[0]

    assert bucket == pytest.approx(risk_percent, abs=1e-9)
