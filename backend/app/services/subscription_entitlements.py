from __future__ import annotations

from dataclasses import dataclass

from app.core.enums import SubscriptionPlan

PLAN_RANK = {
    SubscriptionPlan.STARTER: 0,
    SubscriptionPlan.PRO: 1,
    SubscriptionPlan.ULTIMATE: 2,
}


@dataclass(frozen=True)
class PlanEntitlements:
    account_limit: int
    automated_demo_trading: bool
    advanced_learning_insights: bool


PLAN_ENTITLEMENTS = {
    SubscriptionPlan.STARTER: PlanEntitlements(
        account_limit=1,
        automated_demo_trading=True,
        advanced_learning_insights=False,
    ),
    SubscriptionPlan.PRO: PlanEntitlements(
        account_limit=2,
        automated_demo_trading=True,
        advanced_learning_insights=False,
    ),
    SubscriptionPlan.ULTIMATE: PlanEntitlements(
        account_limit=5,
        automated_demo_trading=True,
        advanced_learning_insights=True,
    ),
}


@dataclass(frozen=True)
class StrategyEntitlement:
    minimum_plan: SubscriptionPlan
    validation_status: str = "RESEARCH"

    @property
    def approved_for_demo(self) -> bool:
        return self.validation_status == "APPROVED_FOR_DEMO"


# Access is cumulative by plan, but validation is a separate mandatory gate.
# None of the current strategies has enough evidence for paid auto-trading.
STRATEGY_ENTITLEMENTS = {
    # Flagship candidate: research access is intentionally available from
    # Starter upward. Demo execution remains blocked by the validation gate.
    "gold_scalp_video_strategy": StrategyEntitlement(SubscriptionPlan.STARTER),
    "rsi_bollinger_mean_reversion": StrategyEntitlement(SubscriptionPlan.STARTER),
    "macd_momentum": StrategyEntitlement(SubscriptionPlan.STARTER),
    "volatility_squeeze_breakout": StrategyEntitlement(SubscriptionPlan.PRO),
    "ema_trend_following": StrategyEntitlement(SubscriptionPlan.PRO),
    "support_resistance_rejection": StrategyEntitlement(SubscriptionPlan.ULTIMATE),
    "adaptive_multi_timeframe_breakout": StrategyEntitlement(SubscriptionPlan.ULTIMATE),
}


@dataclass(frozen=True)
class StrategyAccessDecision:
    allowed: bool
    reason_code: str
    message: str


def entitlements_for(plan: SubscriptionPlan) -> PlanEntitlements:
    return PLAN_ENTITLEMENTS[plan]


def strategy_access_decision(
    *,
    plan: SubscriptionPlan,
    strategy_name: str,
    require_demo_approval: bool = True,
) -> StrategyAccessDecision:
    entitlement = STRATEGY_ENTITLEMENTS.get(strategy_name)
    if entitlement is None:
        return StrategyAccessDecision(
            allowed=False,
            reason_code="STRATEGY_UNKNOWN",
            message=f"Strategy {strategy_name!r} is not in the governed catalog.",
        )

    if PLAN_RANK[plan] < PLAN_RANK[entitlement.minimum_plan]:
        return StrategyAccessDecision(
            allowed=False,
            reason_code="PLAN_UPGRADE_REQUIRED",
            message=(
                f"{strategy_name} requires {entitlement.minimum_plan.value} "
                f"or higher."
            ),
        )

    if require_demo_approval and not entitlement.approved_for_demo:
        return StrategyAccessDecision(
            allowed=False,
            reason_code="STRATEGY_NOT_VALIDATED",
            message=(
                f"{strategy_name} remains research-only until it passes "
                "backtest, walk-forward/OOS, and isolated demo validation."
            ),
        )

    return StrategyAccessDecision(
        allowed=True,
        reason_code="STRATEGY_ALLOWED",
        message=f"{strategy_name} is available for {plan.value}.",
    )
