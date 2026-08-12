from __future__ import annotations

import math
from dataclasses import dataclass

from app.core.trading_limits import MINIMUM_GOLD_ACCOUNT_VALUE_USD


@dataclass(frozen=True)
class InstrumentAccessDecision:
    allowed: bool
    reason_code: str
    message: str


def is_gold_symbol(symbol: str) -> bool:
    normalized = "".join(
        character
        for character in str(symbol).upper()
        if character.isalpha()
    )
    return normalized.startswith("XAU") or normalized.startswith("GOLD")


def gold_account_access_decision(
    *,
    symbol: str,
    balance: float | None,
    equity: float | None,
    currency: str | None,
) -> InstrumentAccessDecision:
    """Require verified USD balance and equity before trading gold.

    Both values must meet the threshold. This prevents floating losses from
    taking an otherwise eligible account below the minimum immediately before
    execution.
    """

    if not is_gold_symbol(symbol):
        return InstrumentAccessDecision(
            allowed=True,
            reason_code="INSTRUMENT_ALLOWED",
            message=f"{symbol} is not subject to the gold account minimum.",
        )

    normalized_currency = str(currency or "").strip().upper()
    if normalized_currency != "USD":
        return InstrumentAccessDecision(
            allowed=False,
            reason_code="GOLD_USD_VALUE_UNVERIFIED",
            message=(
                "Gold trading requires a USD-denominated account until "
                "verified currency conversion is available."
            ),
        )

    try:
        numeric_balance = float(balance)
        numeric_equity = float(equity)
    except (TypeError, ValueError):
        numeric_balance = math.nan
        numeric_equity = math.nan

    if not (
        math.isfinite(numeric_balance)
        and math.isfinite(numeric_equity)
    ):
        return InstrumentAccessDecision(
            allowed=False,
            reason_code="GOLD_ACCOUNT_VALUE_UNAVAILABLE",
            message="Gold trading requires verified live balance and equity.",
        )

    if min(numeric_balance, numeric_equity) < MINIMUM_GOLD_ACCOUNT_VALUE_USD:
        return InstrumentAccessDecision(
            allowed=False,
            reason_code="GOLD_MINIMUM_ACCOUNT_VALUE",
            message=(
                "Gold trading requires both balance and equity to be at least "
                f"${MINIMUM_GOLD_ACCOUNT_VALUE_USD:.0f}."
            ),
        )

    return InstrumentAccessDecision(
        allowed=True,
        reason_code="GOLD_ACCOUNT_VALUE_ALLOWED",
        message="The account meets the gold trading minimum.",
    )
