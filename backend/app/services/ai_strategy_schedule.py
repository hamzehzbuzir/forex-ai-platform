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
    "macd_momentum": StrategySchedule(
        strategy_name="macd_momentum",
        primary_timeframe="M15",
        context_timeframes=("H1",),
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
    # Scoped to AUDUSD ONLY as of 2026-08-30 (narrowed from AUDUSD/
    # NZDUSD): a real 14mo backtest at stop_atr_mult=4.5 (see carry_
    # trade.py's module docstring for the full tuning history) fully
    # passed the validation gate on AUDUSD (57 trades, PF 1.322, Sharpe
    # 0.881) but the SAME settings did not generalize to NZDUSD (PF
    # 1.008, Sharpe 0.039 - essentially breakeven). NZDUSD stays out of
    # live rotation until it has its own real evidence, not a forced
    # re-tune of one small sample.
    "carry_trade": StrategySchedule(
        strategy_name="carry_trade",
        primary_timeframe="H1",
        context_timeframes=("H4",),
        allowed_symbol_roots=("AUDUSD",),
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
