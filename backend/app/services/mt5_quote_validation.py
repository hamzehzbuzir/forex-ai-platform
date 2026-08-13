from __future__ import annotations


def live_quote_available(*, bid: float, ask: float) -> bool:
    """Return whether MT5 supplied a usable executable quote.

    Some DEMO symbols legitimately publish a zero spread, so equality is
    valid.  A crossed market (ask below bid) remains invalid.
    """

    return bid > 0.0 and ask > 0.0 and ask >= bid


def quote_spread(*, bid: float, ask: float) -> float:
    if not live_quote_available(bid=bid, ask=ask):
        raise ValueError("Invalid live Bid/Ask.")
    return ask - bid
