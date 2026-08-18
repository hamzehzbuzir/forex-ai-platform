"""Dynamic lot-size ceiling based on account balance.

This is a hard CEILING layered on top of - never a replacement for - the
existing risk-percent-based sizing in ai_demo_learning_runner.build_candidate
and the broker's own volume_min/volume_max/volume_step constraints. A trade
must satisfy all of them simultaneously:

    final_volume = min(
        risk_based_volume,   # from stop distance + max_risk_percent
        dynamic_max_lot(balance),  # this module
        broker volume_max,
    )
    final_volume floored to broker volume_step,
    final_volume must be >= broker volume_min or the trade is rejected.

XAUUSD below $200 balance/equity is blocked entirely by a separate,
existing gate (app.services.instrument_access_policy) - this module does
not duplicate that check. Below $200 this table has no tier of its own,
so callers fall back to the base 0.01 rung; that keeps small accounts
tradable on non-gold symbols at broker-minimum size instead of being
silently blocked.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LotSizingTier:
    minimum_balance: float
    maximum_lot: float


# Ordered ascending by minimum_balance.
LOT_SIZING_TIERS: tuple[LotSizingTier, ...] = (
    LotSizingTier(minimum_balance=0.0, maximum_lot=0.01),
    LotSizingTier(minimum_balance=200.0, maximum_lot=0.01),
    LotSizingTier(minimum_balance=2_000.0, maximum_lot=0.02),
    LotSizingTier(minimum_balance=4_000.0, maximum_lot=0.03),
    LotSizingTier(minimum_balance=6_000.0, maximum_lot=0.05),
)


def dynamic_max_lot(balance: float) -> float:
    """Return the maximum lot size this account balance is allowed to trade.

    Balances above the highest configured tier ($6,000-$7,999 -> 0.05)
    stay capped at that same 0.05 ceiling until a higher tier is added
    here deliberately - this function never extrapolates upward.
    """
    balance = float(balance)
    applicable = LOT_SIZING_TIERS[0].maximum_lot

    for tier in LOT_SIZING_TIERS:
        if balance >= tier.minimum_balance:
            applicable = tier.maximum_lot
        else:
            break

    return applicable
