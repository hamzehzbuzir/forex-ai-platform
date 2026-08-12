from datetime import datetime, timezone

from app.services.gold_scalp_ai import (
    GoldScalpContext,
    GoldScalpDecision,
    GoldScalpZone,
    ZoneState,
    evaluate_gold_scalp_zone,
    mark_zone_tested,
    mark_trade_taken,
)


def valid_zone():
    return GoldScalpZone(
        price=4357.0,
        direction="BUY",
        source_timeframe="HTF",
        state=ZoneState.FRESH,
        caused_strong_move=True,
        caused_structure_break=True,
        supply_demand_valid=True,
    )


def valid_context(
    reaction=False,
):
    return GoldScalpContext(
        symbol="XAUUSD",
        market_has_liquidity=True,
        timing_valid=True,
        high_impact_news_active=False,
        fib_retracement_valid=True,
        liquidity_context_valid=True,
        price_reaction_confirmed=reaction,
    )


print()
print("=" * 66)
print(" GOLD SCALP AI V1 - PURE TEST")
print("=" * 66)


zone = valid_zone()

result = evaluate_gold_scalp_zone(
    zone,
    valid_context(
        reaction=False,
    ),
)

assert (
    result.decision
    == GoldScalpDecision.WATCH
)

assert (
    result.reason_code
    == "WAITING_FOR_PRICE_REACTION"
)

print("VALID FRESH ZONE -> WATCH = PASS")


result = evaluate_gold_scalp_zone(
    zone,
    valid_context(
        reaction=True,
    ),
)

assert (
    result.decision
    == GoldScalpDecision.READY
)

print("CONFIRMED REACTION -> READY = PASS")


news_context = valid_context(
    reaction=True,
)

news_context.high_impact_news_active = True

result = evaluate_gold_scalp_zone(
    valid_zone(),
    news_context,
)

assert (
    result.reason_code
    == "HIGH_IMPACT_NEWS"
)

print("NEWS FILTER = PASS")


dead_context = valid_context(
    reaction=True,
)

dead_context.market_has_liquidity = False

result = evaluate_gold_scalp_zone(
    valid_zone(),
    dead_context,
)

assert (
    result.reason_code
    == "INSUFFICIENT_MARKET_LIQUIDITY"
)

print("LIQUIDITY TIMING FILTER = PASS")


tested = valid_zone()

mark_zone_tested(
    tested,
    datetime.now(
        timezone.utc
    ),
)

result = evaluate_gold_scalp_zone(
    tested,
    valid_context(
        reaction=True,
    ),
)

assert (
    result.reason_code
    == "ZONE_ALREADY_TESTED"
)

print("SECOND TEST BLOCKED = PASS")


traded = valid_zone()

mark_trade_taken(
    traded
)

result = evaluate_gold_scalp_zone(
    traded,
    valid_context(
        reaction=True,
    ),
)

assert (
    result.reason_code
    == "ONE_ENTRY_ALREADY_USED"
)

print("ONE ENTRY ONLY = PASS")


wrong_symbol = valid_context(
    reaction=True,
)

wrong_symbol.symbol = "EURUSD"

result = evaluate_gold_scalp_zone(
    valid_zone(),
    wrong_symbol,
)

assert (
    result.reason_code
    == "XAUUSD_ONLY"
)

print("XAUUSD ONLY = PASS")


print()
print("=" * 66)
print(" GOLD SCALP AI V1 = PASS")
print("=" * 66)
print("NO MT5 ORDER")
print("NO DATABASE WRITE")
print("NO RUNNER")
print("NO LIVE MONEY")
