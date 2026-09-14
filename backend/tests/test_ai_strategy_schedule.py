import pandas as pd

from ai_trading_engine.strategies import STRATEGY_REGISTRY
from ai_trading_engine.strategies.support_resistance import (
    SupportResistanceRejection,
)
from app.services.ai_strategy_schedule import (
    STRATEGY_SCHEDULES,
    select_required_context,
    strategies_due_for,
    validate_live_zone_entry,
    validate_strategy_schedules,
    watcher_timeframes,
)
from app.services.mt5_closed_candle_watcher import MT5_TIMEFRAMES


def _names(timeframe: str) -> set[str]:
    return {
        schedule.strategy_name
        for schedule in strategies_due_for(timeframe)
    }


def test_every_registered_strategy_has_one_valid_schedule():
    validate_strategy_schedules()

    assert set(STRATEGY_SCHEDULES) == set(STRATEGY_REGISTRY)
    assert set(watcher_timeframes()) == {"M1", "M5", "M15", "H1"}
    assert set(watcher_timeframes()).issubset(MT5_TIMEFRAMES)


def test_gold_1_runs_on_m1_close():
    assert _names("M1") == {"gold_1", "gold_2_zero_reversal", "smc_hazam"}


def test_intraday_strategies_run_only_on_m15_close():
    assert _names("M15") == {
        "macd_momentum",
        "volatility_squeeze_breakout",
        "range_compression_breakout",
    }


def test_zone_strategies_use_m5_confirmation():
    assert _names("M5") == {
        "gold_scalp_video_strategy",
        "rsi_bollinger_mean_reversion",
        "support_resistance_rejection",
        "fx_ema_rsi_atr_scalper",
        "quick_scalp",
    }


def test_gold_scalp_is_xau_m5_with_h1_context():
    schedule = STRATEGY_SCHEDULES["gold_scalp_video_strategy"]

    assert schedule.primary_timeframe == "M5"
    assert schedule.context_timeframes == ("H1",)
    assert schedule.supports_symbol("XAUUSD") is True
    assert schedule.supports_symbol("XAUUSD.a") is True
    assert schedule.supports_symbol("EURUSD") is False
    assert "gold_scalp_video_strategy" not in _names_for_symbol("M5", "EURUSD")


def _names_for_symbol(timeframe: str, symbol: str) -> set[str]:
    return {
        schedule.strategy_name
        for schedule in strategies_due_for(timeframe, symbol=symbol)
    }


def test_structural_and_trend_strategies_run_only_on_h1_close():
    assert _names("H1") == {
        "ema_trend_following",
        "adaptive_multi_timeframe_breakout",
        "double_top_bottom_reversal",
        "carry_trade",
        "fx_overreaction_fade",
    }


def test_adaptive_live_cadence_matches_h1_h4_backtest():
    schedule = STRATEGY_SCHEDULES["adaptive_multi_timeframe_breakout"]

    assert schedule.primary_timeframe == "H1"
    assert schedule.context_timeframes == ("H4",)


def test_only_configured_context_is_passed_to_strategy():
    schedule = STRATEGY_SCHEDULES["adaptive_multi_timeframe_breakout"]
    context = {
        "H4": ["closed-h4"],
        "D1": ["closed-d1"],
    }

    assert select_required_context(context, schedule) == {
        "H4": ["closed-h4"]
    }


def test_unwatched_timeframe_never_schedules_a_strategy():
    # M1 used to be the unwatched example here, but gold_1 now runs on
    # it (see test_gold_1_runs_on_m1_close) - M30 stays genuinely
    # unwatched.
    assert strategies_due_for("M30") == ()


def test_live_zone_is_rechecked_before_candidate_execution():
    schedule = STRATEGY_SCHEDULES["support_resistance_rejection"]

    accepted = validate_live_zone_entry(
        schedule=schedule,
        direction="long",
        indicators={"level": 1.1000, "atr": 0.0010},
        live_entry=1.1002,
        spread_price=0.0001,
    )
    stale = validate_live_zone_entry(
        schedule=schedule,
        direction="long",
        indicators={"level": 1.1000, "atr": 0.0010},
        live_entry=1.1010,
        spread_price=0.0001,
    )

    assert accepted[0] is True
    assert stale[0] is False


def test_support_resistance_uses_h1_zones_for_m5_confirmation(monkeypatch):
    strategy = SupportResistanceRejection()
    m5 = pd.DataFrame({"close": [1.1]})
    h1 = pd.DataFrame({"close": [1.2]})
    captured: dict[str, object] = {}

    def fake_generate(df, symbol, *, structure_df, structure_timeframe):
        captured.update(
            {
                "primary": df,
                "symbol": symbol,
                "structure": structure_df,
                "structure_timeframe": structure_timeframe,
            }
        )
        return None

    monkeypatch.setattr(strategy, "_generate", fake_generate)

    strategy.generate_signal_with_context(
        m5,
        "EURUSD",
        context_candles={"H1": h1},
    )

    assert captured["primary"] is m5
    assert captured["structure"] is h1
    assert captured["structure_timeframe"] == "H1"
