"""
Gold Scalp AI V1

Pure analysis engine.

IMPORTANT:
- XAUUSD only
- NO MT5 order_send
- NO database writes
- NO runner integration
- NO guaranteed win-rate assumptions

The rules in this module are based only on the Gold Scalp method
currently confirmed from the training material / explanations.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

STRATEGY_ID = "gold_scalp_video_strategy"
MINIMUM_PLAN = "STARTER"
VALIDATION_STATUS = "RESEARCH"


class ZoneState(StrEnum):
    FRESH = "FRESH"
    TESTED = "TESTED"
    INVALIDATED = "INVALIDATED"
    TRADED = "TRADED"


class GoldScalpDecision(StrEnum):
    WATCH = "WATCH"
    READY = "READY"
    REJECTED = "REJECTED"


@dataclass
class GoldScalpZone:
    price: float
    direction: str
    source_timeframe: str

    state: ZoneState = ZoneState.FRESH

    # Why this zone exists.
    caused_strong_move: bool = False
    caused_structure_break: bool = False

    # Optional HTF context.
    supply_demand_valid: bool = False

    # First test tracking.
    test_count: int = 0
    first_touch_at: datetime | None = None

    # Only one trade may be taken from a call/setup.
    trade_taken: bool = False

    notes: list[str] = field(default_factory=list)


@dataclass
class GoldScalpContext:
    symbol: str

    market_has_liquidity: bool
    timing_valid: bool
    high_impact_news_active: bool

    # Fib Retracement is used as part of analysis.
    fib_retracement_valid: bool

    # We deliberately keep this generic until the exact
    # teacher rules are fully formalized.
    liquidity_context_valid: bool

    # Current lower-timeframe reaction.
    price_reaction_confirmed: bool = False


@dataclass
class GoldScalpResult:
    decision: GoldScalpDecision
    reason_code: str

    zone_price: float
    direction: str

    details: dict = field(default_factory=dict)


def normalize_direction(value: str) -> str:
    direction = value.strip().upper()

    if direction not in {"BUY", "SELL"}:
        raise ValueError(
            "direction must be BUY or SELL"
        )

    return direction


def evaluate_gold_scalp_zone(
    zone: GoldScalpZone,
    context: GoldScalpContext,
) -> GoldScalpResult:
    """
    Evaluate one Gold scalp zone.

    This DOES NOT open a trade.
    """

    direction = normalize_direction(
        zone.direction
    )

    if context.symbol.upper() != "XAUUSD":
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="XAUUSD_ONLY",
            zone_price=zone.price,
            direction=direction,
        )

    # Zone must originate from higher-timeframe analysis.
    if not zone.source_timeframe:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="NO_HIGH_TIMEFRAME_SOURCE",
            zone_price=zone.price,
            direction=direction,
        )

    # The method focuses on meaningful supply/demand areas,
    # especially areas that produced force / a break.
    if not zone.supply_demand_valid:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="INVALID_SUPPLY_DEMAND_ZONE",
            zone_price=zone.price,
            direction=direction,
        )

    if not (
        zone.caused_strong_move
        or zone.caused_structure_break
    ):
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="ZONE_DID_NOT_CAUSE_STRONG_MOVE_OR_BREAK",
            zone_price=zone.price,
            direction=direction,
        )

    # A tested zone must not automatically become another entry.
    if (
        zone.state == ZoneState.TESTED
        or zone.test_count > 0
    ):
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="ZONE_ALREADY_TESTED",
            zone_price=zone.price,
            direction=direction,
            details={
                "test_count": zone.test_count,
            },
        )

    if zone.state == ZoneState.INVALIDATED:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="ZONE_INVALIDATED",
            zone_price=zone.price,
            direction=direction,
        )

    if (
        zone.state == ZoneState.TRADED
        or zone.trade_taken
    ):
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="ONE_ENTRY_ALREADY_USED",
            zone_price=zone.price,
            direction=direction,
        )

    # No trades around important news.
    if context.high_impact_news_active:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="HIGH_IMPACT_NEWS",
            zone_price=zone.price,
            direction=direction,
        )

    # Scalping needs suitable timing / liquidity.
    if not context.market_has_liquidity:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="INSUFFICIENT_MARKET_LIQUIDITY",
            zone_price=zone.price,
            direction=direction,
        )

    if not context.timing_valid:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="INVALID_SCALP_TIMING",
            zone_price=zone.price,
            direction=direction,
        )

    if not context.liquidity_context_valid:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="LIQUIDITY_CONTEXT_NOT_VALID",
            zone_price=zone.price,
            direction=direction,
        )

    # Fib Retracement is part of the analysis,
    # but we do not invent unconfirmed fib rules here.
    if not context.fib_retracement_valid:
        return GoldScalpResult(
            decision=GoldScalpDecision.REJECTED,
            reason_code="FIB_RETRACEMENT_CONTEXT_NOT_VALID",
            zone_price=zone.price,
            direction=direction,
        )

    # Valid area, but still waiting for execution behavior.
    if not context.price_reaction_confirmed:
        return GoldScalpResult(
            decision=GoldScalpDecision.WATCH,
            reason_code="WAITING_FOR_PRICE_REACTION",
            zone_price=zone.price,
            direction=direction,
            details={
                "zone_state": zone.state.value,
                "source_timeframe": zone.source_timeframe,
            },
        )

    return GoldScalpResult(
        decision=GoldScalpDecision.READY,
        reason_code="GOLD_SCALP_SETUP_READY",
        zone_price=zone.price,
        direction=direction,
        details={
            "zone_state": zone.state.value,
            "source_timeframe": zone.source_timeframe,
            "one_entry_only": True,
        },
    )


def mark_zone_tested(
    zone: GoldScalpZone,
    touched_at: datetime,
) -> None:
    """
    First touch consumes the fresh-zone state.
    """

    zone.test_count += 1

    if zone.first_touch_at is None:
        zone.first_touch_at = touched_at

    zone.state = ZoneState.TESTED


def mark_trade_taken(
    zone: GoldScalpZone,
) -> None:
    """
    This setup/zone has already produced its one allowed entry.
    """

    zone.trade_taken = True
    zone.state = ZoneState.TRADED
