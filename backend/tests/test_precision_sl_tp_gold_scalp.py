import pytest

from app.services.precision_sl_tp import build_precision_sl_tp_plan


def gold_candles(candle_range: float = 3.0) -> list[dict[str, float]]:
    half = candle_range / 2
    return [
        {
            "open": 2400.0 + index * 0.1,
            "high": 2400.0 + half + index * 0.1,
            "low": 2400.0 - half + index * 0.1,
            "close": 2401.0 + index * 0.1,
        }
        for index in range(40)
    ]


@pytest.mark.parametrize(
    ("direction", "expected_sl", "expected_tp"),
    (
        ("long", 2394.0, 2412.0),
        ("short", 2406.0, 2388.0),
    ),
)
def test_gold_scalp_uses_2x_median_range_stop_and_two_to_one_target(
    direction: str,
    expected_sl: float,
    expected_tp: float,
) -> None:
    # candle_range=3.0 -> stop = max(2.0, 2.0 * 3.0) = 6.0, well above the
    # floor so this exercises the dynamic (not floored) path.
    plan = build_precision_sl_tp_plan(
        strategy="gold_scalp_video_strategy",
        direction=direction,
        entry=2400.0,
        primary_candles=gold_candles(candle_range=3.0),
        context_candles=gold_candles(candle_range=3.0),
        spread_price=0.20,
    )

    assert plan.accepted is True
    assert plan.reason == "PRECISION_PLAN_OK"
    assert plan.stop_loss == pytest.approx(expected_sl)
    assert plan.take_profit == pytest.approx(expected_tp)
    assert plan.stop_distance == pytest.approx(6.0)
    assert plan.target_distance == pytest.approx(12.0)
    assert plan.risk_reward == pytest.approx(2.0)
    assert plan.target_basis == "GOLD_RANGE_2X_1_TO_2"


def test_gold_scalp_stop_is_floored_during_extremely_quiet_ranges() -> None:
    # candle_range=0.1 -> 2.0 * 0.1 = 0.2, below GOLD_SCALP_MIN_STOP_DISTANCE
    # (2.0), so the floor should apply instead. Spread must also clear the
    # earlier general spread-vs-range gate (spread/range <= 0.20).
    plan = build_precision_sl_tp_plan(
        strategy="gold_scalp_video_strategy",
        direction="long",
        entry=2400.0,
        primary_candles=gold_candles(candle_range=0.1),
        spread_price=0.01,
    )

    assert plan.accepted is True
    assert plan.stop_distance == pytest.approx(2.0)
    assert plan.target_distance == pytest.approx(4.0)


def test_gold_scalp_still_rejects_an_unsafe_spread() -> None:
    # With the 2x-range stop, SPREAD_TOO_LARGE_VS_STOP's own threshold
    # (spread > 0.15 * 2*range = 0.3*range) is always looser than the
    # general spread-vs-range gate above it (spread > 0.20*range) - so
    # the general gate is what actually catches an unsafe gold spread
    # now. This still verifies gold-scalp trades get rejected on a bad
    # spread, just via the earlier, now-tighter gate.
    plan = build_precision_sl_tp_plan(
        strategy="gold_scalp_video_strategy",
        direction="long",
        entry=2400.0,
        primary_candles=gold_candles(candle_range=3.0),
        spread_price=1.5,
    )

    assert plan.accepted is False
    assert plan.reason == "SPREAD_TOO_LARGE"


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
