from app.core.enums import SubscriptionPlan
from app.services.subscription_entitlements import (
    STRATEGY_ENTITLEMENTS,
    StrategyEntitlement,
    entitlements_for,
    strategy_access_decision,
)


def test_only_account_capacity_increases_by_plan():
    starter = entitlements_for(SubscriptionPlan.STARTER)
    pro = entitlements_for(SubscriptionPlan.PRO)
    ultimate = entitlements_for(SubscriptionPlan.ULTIMATE)

    assert starter.account_limit < pro.account_limit < ultimate.account_limit
    assert starter.automated_demo_trading is True
    assert pro.automated_demo_trading is True
    assert ultimate.automated_demo_trading is True


def test_higher_plans_receive_a_strategy_superset_for_research_access():
    for strategy_name, entitlement in STRATEGY_ENTITLEMENTS.items():
        ultimate = strategy_access_decision(
            plan=SubscriptionPlan.ULTIMATE,
            strategy_name=strategy_name,
            require_demo_approval=False,
        )
        assert ultimate.allowed is True, (strategy_name, entitlement)


def test_unvalidated_strategy_is_blocked_even_for_ultimate(monkeypatch):
    # All real strategies were approved for demo execution 2026-08-19 (see
    # subscription_entitlements.py's comment), so this exercises the gate
    # itself via a synthetic entry rather than asserting a real strategy
    # is still unvalidated - the RESEARCH -> blocked mechanism must keep
    # working for whatever the next not-yet-approved strategy turns out
    # to be.
    monkeypatch.setitem(
        STRATEGY_ENTITLEMENTS,
        "not_yet_approved_strategy",
        StrategyEntitlement(SubscriptionPlan.ULTIMATE),
    )

    decision = strategy_access_decision(
        plan=SubscriptionPlan.ULTIMATE,
        strategy_name="not_yet_approved_strategy",
    )

    assert decision.allowed is False
    assert decision.reason_code == "STRATEGY_NOT_VALIDATED"


def test_all_current_strategies_are_approved_for_demo_execution():
    # These are new and intentionally still RESEARCH (no backtest
    # evidence yet) - every other strategy already cleared that gate
    # and stays approved. gold_1 passed its own validation (short-only
    # config, 2026-08-24) and moved to the approved set below.
    # gold_scalp_video_strategy was retired back to RESEARCH on
    # 2026-08-24 (real live evidence: 87 trades, PF 0.306, -$392.38 -
    # see subscription_entitlements.py's comment on that entry).
    # carry_trade passed its own validation gate (AUDUSD only,
    # stop_atr_mult=4.5) on 2026-08-30 and moved to the approved set
    # below - see subscription_entitlements.py's comment on that entry.
    # gold_2_zero_reversal was paused 2026-08-25 and resumed 2026-09-02
    # at the account owner's request; its 2026-08-24 validation pass
    # stood the whole time - see that entry's comment.
    # ema_trend_following, support_resistance_rejection,
    # volatility_squeeze_breakout and adaptive_multi_timeframe_breakout
    # were retired 2026-09-02 after the first backtest ever run against
    # their real live SL/TP path (precision_sl_tp.py) showed all four
    # losing; fx_ema_rsi_atr_scalper was retired the same day, its
    # negative evidence having stood since 2026-08-21. See each entry's
    # comment in subscription_entitlements.py.
    # rsi_bollinger_mean_reversion joined them 2026-09-06: the numbers it
    # was kept on (PF 1.372) omitted the regime and zone-distance gates;
    # modelling both puts its real PF at 1.040, under the 1.20 bar.
    # macd_momentum joined them 2026-09-14: 74 trades at PF 1.252 became
    # 449 trades at PF 0.952 once the sample covered 5.6 years.
    unapproved = {
        "macd_momentum",
        "range_compression_breakout",
        "double_top_bottom_reversal",
        "gold_scalp_video_strategy",
        "smc_hazam",
        "quick_scalp",
        "ema_trend_following",
        "support_resistance_rejection",
        "volatility_squeeze_breakout",
        "adaptive_multi_timeframe_breakout",
        "fx_ema_rsi_atr_scalper",
        "rsi_bollinger_mean_reversion",
    }
    for strategy_name in STRATEGY_ENTITLEMENTS:
        decision = strategy_access_decision(
            plan=SubscriptionPlan.ULTIMATE,
            strategy_name=strategy_name,
        )

        if strategy_name in unapproved:
            assert decision.allowed is False, strategy_name
            assert decision.reason_code == "STRATEGY_NOT_VALIDATED"
            continue

        assert decision.allowed is True, strategy_name
        assert decision.reason_code == "STRATEGY_ALLOWED"


def test_flagship_candidate_research_is_available_to_every_plan():
    for plan in SubscriptionPlan:
        decision = strategy_access_decision(
            plan=plan,
            strategy_name="gold_scalp_video_strategy",
            require_demo_approval=False,
        )

        assert decision.allowed is True


def test_flagship_candidate_is_retired_to_research_only():
    # Retired 2026-08-24 (see subscription_entitlements.py's comment on
    # this entry): real live evidence (87 trades, PF 0.306, -$392.38)
    # showed this EMA/RSI/ATR implementation never matched the course it
    # was named after. gold_1/gold_2_zero_reversal are the strategies
    # that actually passed validation on that course's methodology.
    decision = strategy_access_decision(
        plan=SubscriptionPlan.STARTER,
        strategy_name="gold_scalp_video_strategy",
    )

    assert decision.allowed is False
    assert decision.reason_code == "STRATEGY_NOT_VALIDATED"


def test_starter_cannot_access_ultimate_strategy():
    decision = strategy_access_decision(
        plan=SubscriptionPlan.STARTER,
        strategy_name="support_resistance_rejection",
        require_demo_approval=False,
    )

    assert decision.allowed is False
    assert decision.reason_code == "PLAN_UPGRADE_REQUIRED"
