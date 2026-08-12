from app.core.enums import SubscriptionPlan
from app.services.subscription_entitlements import (
    STRATEGY_ENTITLEMENTS,
    entitlements_for,
    strategy_access_decision,
)


def test_plan_limits_increase_cumulatively_without_promising_profit():
    starter = entitlements_for(SubscriptionPlan.STARTER)
    pro = entitlements_for(SubscriptionPlan.PRO)
    ultimate = entitlements_for(SubscriptionPlan.ULTIMATE)

    assert starter.account_limit < pro.account_limit < ultimate.account_limit
    assert starter.maximum_open_trades < pro.maximum_open_trades < ultimate.maximum_open_trades
    assert starter.automated_demo_trading is False
    assert pro.automated_demo_trading is True


def test_higher_plans_receive_a_strategy_superset_for_research_access():
    for strategy_name, entitlement in STRATEGY_ENTITLEMENTS.items():
        ultimate = strategy_access_decision(
            plan=SubscriptionPlan.ULTIMATE,
            strategy_name=strategy_name,
            require_demo_approval=False,
        )
        assert ultimate.allowed is True, (strategy_name, entitlement)


def test_unvalidated_strategy_is_blocked_even_for_ultimate():
    decision = strategy_access_decision(
        plan=SubscriptionPlan.ULTIMATE,
        strategy_name="adaptive_multi_timeframe_breakout",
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
