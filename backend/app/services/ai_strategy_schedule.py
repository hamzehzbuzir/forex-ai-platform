from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from ai_trading_engine.strategies import STRATEGY_REGISTRY

SUPPORTED_RUNNER_TIMEFRAMES = (
    "M1",
    "M5",
    "M15",
    "H1",
)

TriggerKind = Literal[
    "closed_candle",
    "zone_confirmation",
]


@dataclass(frozen=True, slots=True)
class StrategySchedule:
    """Closed-candle cadence used by the DEMO execution runner."""

    strategy_name: str
    primary_timeframe: str
    context_timeframes: tuple[str, ...]
    trigger_kind: TriggerKind = "closed_candle"
    long_zone_indicator: str | None = None
    short_zone_indicator: str | None = None
    max_zone_distance_atr: float = 0.0
    allowed_symbol_roots: tuple[str, ...] = ()

    def supports_symbol(self, symbol: str) -> bool:
        if not self.allowed_symbol_roots:
            return True
        normalized = "".join(
            character for character in str(symbol).upper() if character.isalnum()
        )
        return any(normalized.startswith(root) for root in self.allowed_symbol_roots)


# These schedules are intentionally explicit. A strategy is evaluated only
# after its own primary candle closes; higher-timeframe candles are context,
# never independent triggers for that strategy.
STRATEGY_SCHEDULES: dict[str, StrategySchedule] = {
    "ema_trend_following": StrategySchedule(
        strategy_name="ema_trend_following",
        primary_timeframe="H1",
        context_timeframes=("H4",),
    ),
    # Explicitly scoped 2026-09-06. This entry had no symbol restriction,
    # which was harmless while the runner watched only majors - but the
    # watchlist is now growing with cross pairs added for carry_trade,
    # and an unrestricted entry would silently start trading symbols this
    # strategy has never been measured on. These six are exactly the
    # symbols it was validated across (74 trades, PF 1.252, Sharpe-
    # equivalent expectancy +0.163R, through the real live SL/TP path -
    # see scripts/backtest_precision_sl_tp.py). Widen this list only
    # after a symbol has its own passing result.
    "macd_momentum": StrategySchedule(
        strategy_name="macd_momentum",
        primary_timeframe="M15",
        context_timeframes=("H1",),
        allowed_symbol_roots=("EURUSD", "GBPUSD", "USDJPY", "USDCAD", "AUDUSD", "XAUUSD"),
    ),
    "rsi_bollinger_mean_reversion": StrategySchedule(
        strategy_name="rsi_bollinger_mean_reversion",
        primary_timeframe="M5",
        context_timeframes=("M15",),
        trigger_kind="zone_confirmation",
        long_zone_indicator="bb_lower",
        short_zone_indicator="bb_upper",
        max_zone_distance_atr=0.35,
    ),
    "support_resistance_rejection": StrategySchedule(
        strategy_name="support_resistance_rejection",
        primary_timeframe="M5",
        context_timeframes=("H1",),
        trigger_kind="zone_confirmation",
        long_zone_indicator="level",
        short_zone_indicator="level",
        max_zone_distance_atr=0.35,
    ),
    "volatility_squeeze_breakout": StrategySchedule(
        strategy_name="volatility_squeeze_breakout",
        primary_timeframe="M15",
        context_timeframes=("H1",),
    ),
    # The dedicated 10,000-candle backtest for this strategy is H1 with H4
    # confirmation. Keep the live runner on the exact same cadence.
    "adaptive_multi_timeframe_breakout": StrategySchedule(
        strategy_name="adaptive_multi_timeframe_breakout",
        primary_timeframe="H1",
        context_timeframes=("H4",),
    ),
    "gold_scalp_video_strategy": StrategySchedule(
        strategy_name="gold_scalp_video_strategy",
        primary_timeframe="M5",
        context_timeframes=("H1",),
        allowed_symbol_roots=("XAUUSD", "GOLD"),
    ),
    "range_compression_breakout": StrategySchedule(
        strategy_name="range_compression_breakout",
        primary_timeframe="M15",
        context_timeframes=("H1",),
    ),
    # Backtest showed the edge only on USDJPY/AUDUSD (EURUSD/GBPUSD
    # clearly lose money on the same rules) - scoped here to match the
    # actual evidence rather than the full major roster.
    "double_top_bottom_reversal": StrategySchedule(
        strategy_name="double_top_bottom_reversal",
        primary_timeframe="H1",
        context_timeframes=("H4",),
        allowed_symbol_roots=("USDJPY", "AUDUSD"),
    ),
    # Backtest (2026-08-21, 6,000 M5 candles) failed clearly on all 4
    # majors tested (PF 0.63-0.67) - approved for demo anyway at the
    # user's explicit request, to observe live behaviour directly
    # rather than iterate further on backtests. Gold excluded; it has
    # its own dedicated strategy.
    "fx_ema_rsi_atr_scalper": StrategySchedule(
        strategy_name="fx_ema_rsi_atr_scalper",
        primary_timeframe="M5",
        context_timeframes=("H1",),
        allowed_symbol_roots=("EURUSD", "GBPUSD", "USDJPY", "AUDUSD"),
    ),
    # Sourced from actually transcribing the gold scalp video course
    # (2026-08-23) - a discretionary supply/demand system, M1 entry
    # against H4 structure, exactly as the course teaches it. Backtest
    # (2026-08-24, 14mo M1 history, 400k bars): mixed long+short fails
    # the profit-factor/Sharpe gate; short-only alone clears every
    # threshold (55 trades, PF 1.32, Sharpe 1.13). Approved for demo
    # on that evidence - see subscription_entitlements.py and
    # gold_supply_demand.py's module docstring for the full picture.
    # A larger (~3.3yr) confirmation run was started but killed before
    # completion at the account owner's request, for time.
    "gold_1": StrategySchedule(
        strategy_name="gold_1",
        primary_timeframe="M1",
        context_timeframes=("H4",),
        allowed_symbol_roots=("XAUUSD", "GOLD"),
    ),
    # "Zero Reversal" (صفر انعكاس) scalp variant of gold_1, sourced from
    # the same original course transcripts (video_03) - re-derived
    # 2026-08-24 after the course's own instructor sent live scalp-zone
    # levels. Same M1/H4 structure as gold_1, but a lighter entry
    # confirmation and a scalp-sized target. Backtest passed the full
    # validation gate outright (72 trades, PF 1.238, Sharpe 1.022,
    # consistency 0.833, max DD 2.00%) after a 7-step evidence-based
    # tuning arc - see Gold2ZeroReversal's own docstring for the full
    # history, every step a real backtest, not a guess.
    "gold_2_zero_reversal": StrategySchedule(
        strategy_name="gold_2_zero_reversal",
        primary_timeframe="M1",
        context_timeframes=("H4",),
        allowed_symbol_roots=("XAUUSD", "GOLD"),
    ),
    # Sourced from a separate 11-video course covering SMC/CRT/Hazam
    # candle (2026-08-25), confirmed via a dedicated transcript-research
    # pass to be one integrated system (SMC structure finds the zone,
    # the Hazam candle - literally the same thing the course calls an
    # "Order Block" - is the universal entry-trigger inside it), not
    # three standalone strategies. Unlike gold_1/gold_2, nothing in this
    # course is gold-specific, so no symbol restriction here - the
    # account owner explicitly asked this be tested across multiple
    # symbols, not just gold. No backtest evidence yet as of
    # registration - stays RESEARCH-only (see subscription_
    # entitlements.py) until a real multi-symbol backtest is run.
    "smc_hazam": StrategySchedule(
        strategy_name="smc_hazam",
        primary_timeframe="M1",
        context_timeframes=("H4",),
    ),
    # Built 2026-08-26 at the account owner's explicit request: real
    # production data showed the account's other approved strategies
    # combined logged only 6 trade decisions in 30 days (excluding
    # gold_scalp_video_strategy, since retired) - too quiet for a
    # monthly-subscription product. This one exists specifically for
    # trade frequency (a simple RSI recovery-cross, not zone/structure-
    # based), deliberately risk-controlled with a tight stop and near-
    # 1:1 target rather than a large asymmetric payoff. No context
    # timeframe is actually used by the strategy's own logic (plain
    # generate_signal, same pattern as macd_momentum) - M15 here only
    # satisfies the schedule's mandatory context requirement. No
    # backtest evidence yet - stays RESEARCH-only (see subscription_
    # entitlements.py) until a real backtest is run and reported.
    "quick_scalp": StrategySchedule(
        strategy_name="quick_scalp",
        primary_timeframe="M5",
        context_timeframes=("M15",),
        allowed_symbol_roots=("XAUUSD", "GOLD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD"),
    ),
    # Built 2026-08-29 after researching what real AI/quant trading
    # funds use: the roster covers Trend Following and Mean Reversion
    # but nothing in the interest-rate-differential ("carry") family.
    # H1 primary since H4 isn't a valid runner trigger timeframe
    # (SUPPORTED_RUNNER_TIMEFRAMES); H4 context is declared to satisfy
    # the schedule but not actually used by the strategy's own logic
    # (same pattern as quick_scalp).
    # Symbol scope is earned per symbol, never assumed: AUDUSD passed on
    # 2026-08-30 at stop_atr_mult=4.5 (57 trades, PF 1.322, Sharpe 0.881)
    # while NZDUSD failed the identical settings (PF 1.008), so NZDUSD
    # was dropped rather than re-tuned.
    #
    # Widened 2026-09-06 after checking real MT5 swap rates across 22
    # cross pairs and finding seven with genuine positive carry, several
    # stronger than AUDUSD's +6.3 points/day. All seven were backtested
    # at the same stop_atr_mult=4.5 over ~14 months of real H1 history;
    # two passed the full gate outright, and both beat AUDUSD:
    #
    #   GBPAUD  38 trades  PF 1.686  Sharpe 1.073  +5.81%   <- added
    #   AUDJPY  44 trades  PF 1.539  Sharpe 1.019  +4.17%   <- added
    #   AUDUSD  57 trades  PF 1.322  Sharpe 0.881  +2.75%
    #   EURAUD  23 trades  PF 2.036 - best PF of all, but under the
    #           30-trade minimum, so it stays out until it has the sample
    #   AUDCAD (0.985), AUDCHF (0.885), EURNZD (0.684), GBPNZD (0.646)
    #           all failed and stay out.
    #
    # Note the pattern: strong carry alone does not make a symbol
    # tradeable here - AUDCHF has more carry than AUDJPY and still loses.
    #
    # Narrowed to AUDJPY ALONE later the same day, after re-running every
    # candidate on ~4 years (30k H1 bars) instead of ~14 months. Three of
    # the four collapsed to breakeven once the sample was large enough,
    # including the symbol that had been live since 2026-08-30:
    #
    #             14mo PF      4yr PF   4yr trades
    #   EURAUD      2.036       0.990          143
    #   AUDUSD      1.322       0.995          188   <- was live, removed
    #   GBPAUD      1.686       0.995          152   <- added hours earlier, removed
    #   AUDJPY      1.539       1.212          158   <- survives, kept
    #
    # The 4-year runs are if anything generous to the strategy: they
    # apply today's swap rates to 2021-22, crediting carry income that
    # did not exist then. AUDJPY holding up under that is meaningful, and
    # economically coherent - it is the textbook carry pair (high-yield
    # AUD against zero-yield JPY), a differential that was genuinely
    # persistent across the whole window, unlike AUDUSD where both
    # central banks were hiking together.
    #
    # The wider lesson, which cost two wrong calls this week: a ~50-70
    # trade sample is not evidence. AUDUSD cleared the 30-trade gate on
    # 57 trades while having no real edge at all.
    "carry_trade": StrategySchedule(
        strategy_name="carry_trade",
        primary_timeframe="H1",
        context_timeframes=("H4",),
        allowed_symbol_roots=("AUDJPY",),
    ),
    # Built 2026-09-14 from the FX overreaction literature (Larson &
    # Madura 2001; Parikakis & Syriopoulos 2008) - see overreaction_fade.py's
    # module docstring. H1 primary; H4 context is declared to satisfy the
    # schedule and not used by the strategy (same pattern as carry_trade).
    # Backtested the same day on 60k H1 bars per symbol and FAILED on every
    # one (1,108 trades, PF 0.914) - an event study shows the reversal the
    # papers describe is absent from 2017-2026 data. RESEARCH-only, never
    # approved; the unrestricted symbol list only matters for that
    # research logging.
    "fx_overreaction_fade": StrategySchedule(
        strategy_name="fx_overreaction_fade",
        primary_timeframe="H1",
        context_timeframes=("H4",),
    ),
}


def validate_strategy_schedules(
    registry_names: Iterable[str] | None = None,
) -> None:
    names = set(registry_names or STRATEGY_REGISTRY)
    configured = set(STRATEGY_SCHEDULES)

    if configured != names:
        missing = sorted(names - configured)
        extra = sorted(configured - names)
        raise RuntimeError(
            "Strategy schedule registry mismatch: "
            f"missing={missing}, extra={extra}."
        )

    for name, schedule in STRATEGY_SCHEDULES.items():
        if schedule.strategy_name != name:
            raise RuntimeError(f"Strategy schedule key/name mismatch: {name}.")
        if schedule.primary_timeframe not in SUPPORTED_RUNNER_TIMEFRAMES:
            raise RuntimeError(
                f"Unsupported runner trigger timeframe for {name}: "
                f"{schedule.primary_timeframe}."
            )
        if not schedule.context_timeframes:
            raise RuntimeError(f"No context timeframe configured for {name}.")
        if schedule.primary_timeframe in schedule.context_timeframes:
            raise RuntimeError(f"Primary timeframe repeated as context for {name}.")
        if schedule.trigger_kind not in {"closed_candle", "zone_confirmation"}:
            raise RuntimeError(f"Unsupported trigger kind for {name}.")
        if schedule.trigger_kind == "zone_confirmation":
            if not schedule.long_zone_indicator or not schedule.short_zone_indicator:
                raise RuntimeError(f"Zone indicators are incomplete for {name}.")
            if schedule.max_zone_distance_atr <= 0.0:
                raise RuntimeError(f"Invalid zone distance for {name}.")


def watcher_timeframes() -> tuple[str, ...]:
    validate_strategy_schedules()
    return tuple(
        timeframe
        for timeframe in SUPPORTED_RUNNER_TIMEFRAMES
        if any(
            schedule.primary_timeframe == timeframe
            for schedule in STRATEGY_SCHEDULES.values()
        )
    )


def strategies_due_for(
    timeframe: str,
    *,
    symbol: str | None = None,
) -> tuple[StrategySchedule, ...]:
    normalized = str(timeframe).strip().upper()
    return tuple(
        schedule
        for schedule in STRATEGY_SCHEDULES.values()
        if schedule.primary_timeframe == normalized
        and (symbol is None or schedule.supports_symbol(symbol))
    )


def select_required_context(
    context_candles: Mapping[str, object] | None,
    schedule: StrategySchedule,
) -> dict[str, object]:
    if not context_candles:
        return {}

    normalized = {
        str(timeframe).strip().upper(): candles
        for timeframe, candles in context_candles.items()
    }

    def has_candles(value: object) -> bool:
        if value is None:
            return False
        try:
            return len(value) > 0  # type: ignore[arg-type]
        except TypeError:
            return True

    return {
        timeframe: normalized[timeframe]
        for timeframe in schedule.context_timeframes
        if timeframe in normalized and has_candles(normalized[timeframe])
    }


def validate_live_zone_entry(
    *,
    schedule: StrategySchedule,
    direction: str,
    indicators: Mapping[str, object] | None,
    live_entry: float,
    spread_price: float,
) -> tuple[bool, str | None, float | None, float | None]:
    """Recheck that a zone signal is still executable at the live quote."""

    if schedule.trigger_kind != "zone_confirmation":
        return True, None, None, None

    normalized_direction = str(direction).strip().lower()
    indicator_name = (
        schedule.long_zone_indicator
        if normalized_direction == "long"
        else schedule.short_zone_indicator
    )
    values = indicators or {}

    try:
        zone_price = float(values[indicator_name])  # type: ignore[index]
        atr_value = abs(float(values["atr"]))
    except (KeyError, TypeError, ValueError):
        return False, indicator_name, None, None

    maximum_distance = max(
        atr_value * schedule.max_zone_distance_atr,
        max(0.0, float(spread_price)) * 2.0,
    )
    if zone_price <= 0.0 or atr_value <= 0.0 or maximum_distance <= 0.0:
        return False, indicator_name, zone_price, maximum_distance

    accepted = abs(float(live_entry) - zone_price) <= maximum_distance
    return accepted, indicator_name, zone_price, maximum_distance


validate_strategy_schedules()
