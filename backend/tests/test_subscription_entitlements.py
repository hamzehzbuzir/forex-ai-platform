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
    # Exercises the gate itself via a synthetic entry rather than a real
    # strategy - the RESEARCH -> blocked mechanism must keep working for
    # whatever the next not-yet-approved strategy turns out to be.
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


def test_only_the_carry_forward_test_is_approved_for_demo():
    # Gate A (2026-11-07, 10 years of Dukascopy data): no strategy passes.
    # gold_1 and gold_2_zero_reversal failed every check and were retired;
    # carry_trade (PF 1.11 unseen) stays on demo only as a forward test.
    # Every earlier retirement is explained on its entry in
    # subscription_entitlements.py. Adding a strategy here needs a Gate A
    # pass first.
    approved = {
        name for name, e in STRATEGY_ENTITLEMENTS.items() if e.approved_for_demo
    }
    assert approved == {"carry_trade"}
    unapproved = set(STRATEGY_ENTITLEMENTS) - approved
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
    # was named after.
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
