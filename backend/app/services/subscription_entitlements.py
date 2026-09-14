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


# Access is cumulative by plan; validation is a separate mandatory gate.
# Approved for demo execution 2026-08-19 at the account owner's explicit
# direction, ahead of the formal backtest/walk-forward/OOS evidence this
# gate was originally designed to require - deliberately accepted risk on
# a demo (non-real-money) account to observe live behaviour end-to-end.
STRATEGY_ENTITLEMENTS = {
    # Retired from demo execution 2026-08-24. This strategy (implemented
    # in xau_ema_rsi_atr_scalper.py, a generic EMA/RSI/ATR crossover
    # scalper) was built before the course videos were ever transcribed -
    # it was a guess at what "gold scalp video" might mean, approved for
    # demo on 2026-08-19 with no backtest evidence at all. Once the
    # actual course content was transcribed and read, it turned out to
    # teach a discretionary supply/demand system with no relationship to
    # EMA/RSI/ATR whatsoever. Real live results confirm the mismatch:
    # 87 closed trades, 22.99% win rate, PF 0.306, -$392.38 net (queried
    # from mt5_deals via ai_trade_decisions, 2026-08-24) - not a small-
    # sample fluke. gold_1 and gold_2_zero_reversal are the actual
    # faithful implementation of this course, each independently passing
    # the full validation gate on real backtest evidence - they replace
    # this strategy rather than "fixing" a system that was never built
    # on the right methodology to begin with.
    "gold_scalp_video_strategy": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # Retired from demo execution 2026-09-06, four days after being kept
    # on numbers that turned out to be inflated. The 2026-09-02 sweep
    # that justified keeping it (PF 1.372) did not model two live gates:
    # the market-regime filter and the zone-distance recheck. With both
    # modelled, real PF is 1.040 - marginally profitable, but under the
    # 1.20 gate that exists precisely to cover costs a backtest doesn't
    # capture. Widening max_zone_distance_atr to 1.00 was tested as a
    # rescue: it tripled trade count (62 -> 203) and barely moved profit
    # factor (1.040 -> 1.069), still under the gate, and did nothing for
    # the real symptom - 61% of losers still died within 10 minutes, on
    # an 8-pip average stop.
    #
    # Root cause, confirmed across both zone_confirmation strategies:
    # requiring the live quote to sit within max_zone_distance_atr of the
    # level means only entries glued to that level ever execute, and a
    # stop derived from the same level is then necessarily tiny. Compare
    # macd_momentum, which is not zone-confirmation: 56-pip average stop,
    # zero losers dead inside 10 minutes, PF 1.252.
    "rsi_bollinger_mean_reversion": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # Retired from demo execution 2026-09-14 by the same sample-size check
    # that removed three carry_trade symbols on 09-07. Its approval rested
    # on 74 trades (PF 1.252) over ~14 months; re-run on 5.6 years through
    # the identical live SL/TP path (scripts/backtest_precision_sl_tp.py
    # --bar-multiplier=5.6, 140k M15 bars per symbol, six symbols) it
    # executed 449 trades at a 27.8% win rate, PF 0.952, expectancy
    # -0.035R. The short sample was noise, not edge. It was, after
    # PR #28, the only strategy actually able to place a live order.
    "macd_momentum": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # The four entries below were retired from demo execution 2026-09-02
    # on the first real evidence any of them has ever had. They run
    # through precision_sl_tp.py, which rebuilds their SL/TP live and had
    # never been backtested at all - so their original approvals rested
    # on nothing that reflected live behaviour. backend/scripts/backtest_
    # precision_sl_tp.py now reproduces that exact path; across 6 symbols
    # and real broker spreads all four lose money, at the current
    # max_stop_median_range and at a widened 3.00 alike:
    #
    #   support_resistance_rejection       PF 0.932 / 0.920  (2176 trades)
    #   volatility_squeeze_breakout        PF 0.752 / 0.819  (  94 trades)
    #   adaptive_multi_timeframe_breakout  PF 0.739 / 0.813  (  68 trades)
    #   ema_trend_following                PF 0.220 / 0.171  (   8 trades)
    #
    # ema_trend_following is the worst of the four and effectively inert
    # besides: 454 raw signals over 14 months produced 8 executed trades,
    # because 85% were rejected as STOP_TOO_FAR_WAIT_OR_REJECT.
    # rsi_bollinger_mean_reversion and macd_momentum went through the
    # same sweep and passed, so they stay approved above.
    "volatility_squeeze_breakout": StrategyEntitlement(
        SubscriptionPlan.PRO
    ),
    "ema_trend_following": StrategyEntitlement(
        SubscriptionPlan.PRO
    ),
    "support_resistance_rejection": StrategyEntitlement(
        SubscriptionPlan.ULTIMATE
    ),
    "adaptive_multi_timeframe_breakout": StrategyEntitlement(
        SubscriptionPlan.ULTIMATE
    ),
    # New, unvalidated: stays at the default RESEARCH status (no
    # validation_status override) until it passes backtest/walk-forward
    # evidence and gets an explicit demo-approval decision, same gate
    # every other strategy above went through first.
    "range_compression_breakout": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    "double_top_bottom_reversal": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # Approved for demo 2026-08-24 on real evidence, not a risk-acceptance
    # override: the short-only configuration (Gold1SupplyDemand now
    # defaults to allow_long=False) passed the full validation gate -
    # 55 trades/14mo, PF 1.32, Sharpe 1.13, consistency 0.67, max DD
    # 2.9%. Mixed long+short had failed it (PF 1.06, Sharpe 0.37); see
    # gold_supply_demand.py's module docstring for the full comparison.
    "gold_1": StrategyEntitlement(
        SubscriptionPlan.STARTER, validation_status="APPROVED_FOR_DEMO"
    ),
    # Retired from demo execution 2026-09-02. Its backtest evidence was
    # negative from the start (PF 0.63-0.67 on all 4 majors tested,
    # 2026-08-21); it was approved anyway at the account owner's explicit,
    # informed request, as a deliberate risk acceptance on demo money, to
    # watch live behaviour rather than iterate further on backtests. That
    # observation period is over: the account owner's priority is now
    # winning trades, and this strategy has never had evidence it can
    # produce them. Unlike the four retired above, nothing new was
    # measured here - the original negative result was always sufficient,
    # it was simply overridden at the time.
    "fx_ema_rsi_atr_scalper": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # Re-approved for demo 2026-09-02 at the account owner's request,
    # on the strength of its own already-standing validation evidence -
    # it passed the full gate on 2026-08-24 after a 7-step evidence-based
    # tuning arc (short-only, light confirmation, skip first zone touch,
    # 1.3:1 target, tighter stop - 72 trades/14mo, PF 1.238, Sharpe
    # 1.022, consistency 0.833, max DD 2.00%; see Gold2ZeroReversal's own
    # docstring in gold_supply_demand.py for the full history). It had
    # been paused from live execution 2026-08-25 as a precaution, not
    # for any performance reason, and had 0 live trades at the time -
    # so nothing is being walked back by resuming it. Caveat that stands:
    # the margin over the PF 1.20 gate is thin (1.238), so this one is
    # worth watching more closely than gold_1 (PF 1.32) once real live
    # trades start landing.
    "gold_2_zero_reversal": StrategyEntitlement(
        SubscriptionPlan.STARTER, validation_status="APPROVED_FOR_DEMO"
    ),
    # New, unvalidated (2026-08-25): stays at the default RESEARCH status
    # until a real multi-symbol backtest passes the same gate every
    # other strategy above went through first. See smc_hazam.py's
    # module docstring for the source material and mechanic.
    "smc_hazam": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # New, unvalidated (2026-08-26): stays at the default RESEARCH
    # status until a real backtest is run and reported. See
    # quick_scalp.py's module docstring - built for trade frequency,
    # not to chase the same profit-factor bar as the other strategies.
    "quick_scalp": StrategyEntitlement(
        SubscriptionPlan.STARTER
    ),
    # Approved for demo 2026-08-30 on real evidence, scoped to AUDUSD
    # only: a 14mo H1 backtest with swap accrual enabled (stop_atr_mult
    # widened from 2.5 to 4.5, now the strategy's default) fully passed
    # the validation gate - 57 trades, PF 1.322, Sharpe 0.881,
    # consistency 0.667, max DD 1.58%, +2.75% return. The same settings
    # did NOT generalize to NZDUSD (PF 1.008, Sharpe 0.039) - see
    # ai_strategy_schedule.py's allowed_symbol_roots for this strategy
    # (AUDUSD only) and carry_trade.py's module docstring for the full
    # tuning history.
    "carry_trade": StrategyEntitlement(
        SubscriptionPlan.STARTER, validation_status="APPROVED_FOR_DEMO"
    ),
}


@dataclass(frozen=True)
class StrategyAccessDecision:
    allowed: bool
    reason_code: str
    message: str


def entitlements_for(plan: SubscriptionPlan) -> PlanEntitlements:
    return PLAN_ENTITLEMENTS[plan]


def is_demo_approved(strategy_name: str) -> bool:
    entitlement = STRATEGY_ENTITLEMENTS.get(strategy_name)
    return entitlement is not None and entitlement.approved_for_demo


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
