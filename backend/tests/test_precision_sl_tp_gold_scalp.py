import pytest

from app.services.precision_sl_tp import build_precision_sl_tp_plan


def gold_candles() -> list[dict[str, float]]:
    return [
        {
            "open": 2400.0 + index * 0.1,
            "high": 2402.0 + index * 0.1,
            "low": 2398.0 + index * 0.1,
            "close": 2401.0 + index * 0.1,
        }
        for index in range(40)
    ]


@pytest.mark.parametrize(
    ("direction", "expected_sl", "expected_tp"),
    (
        ("long", 2397.0, 2406.0),
        ("short", 2403.0, 2394.0),
    ),
)
def test_gold_scalp_uses_fixed_30_pip_stop_and_two_to_one_target(
    direction: str,
    expected_sl: float,
    expected_tp: float,
) -> None:
    plan = build_precision_sl_tp_plan(
        strategy="gold_scalp_video_strategy",
        direction=direction,
        entry=2400.0,
        primary_candles=gold_candles(),
        context_candles=gold_candles(),
        spread_price=0.20,
    )

    assert plan.accepted is True
    assert plan.reason == "PRECISION_PLAN_OK"
    assert plan.stop_loss == pytest.approx(expected_sl)
    assert plan.take_profit == pytest.approx(expected_tp)
    assert plan.stop_distance == pytest.approx(3.0)
    assert plan.target_distance == pytest.approx(6.0)
    assert plan.risk_reward == pytest.approx(2.0)
    assert plan.target_basis == "FIXED_GOLD_30_PIP_1_TO_2"


def test_gold_scalp_still_rejects_an_unsafe_spread() -> None:
    plan = build_precision_sl_tp_plan(
        strategy="gold_scalp_video_strategy",
        direction="long",
        entry=2400.0,
        primary_candles=gold_candles(),
        spread_price=0.50,
    )

    assert plan.accepted is False
    assert plan.reason == "SPREAD_TOO_LARGE_VS_STOP"


@pytest.mark.parametrize("bad_entry", (float("nan"), float("inf"), float("-inf")))
def test_gold_scalp_rejects_non_finite_entry_instead_of_producing_nan_sl_tp(
    bad_entry: float,
) -> None:
    """Regression: entry <= 0.0 alone lets NaN/inf through (NaN compares
    False against every ordering check), and unlike the general structural
    path, the gold-scalp branch has no later geometry assertion to catch
    it - it would otherwise return accepted=True with NaN stop_loss/take_profit.
    """
    plan = build_precision_sl_tp_plan(
        strategy="gold_scalp_video_strategy",
        direction="long",
        entry=bad_entry,
        primary_candles=gold_candles(),
        spread_price=0.20,
    )

    assert plan.accepted is False
    assert plan.reason == "INVALID_ENTRY"
