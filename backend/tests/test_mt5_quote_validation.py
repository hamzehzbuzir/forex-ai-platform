import pytest

from app.services.mt5_quote_validation import live_quote_available, quote_spread


def test_positive_zero_spread_quote_is_valid():
    assert live_quote_available(bid=1.15355, ask=1.15355) is True
    assert quote_spread(bid=1.15355, ask=1.15355) == 0.0


@pytest.mark.parametrize(
    ("bid", "ask"),
    [(0.0, 1.0), (1.0, 0.0), (1.1, 1.0)],
)
def test_missing_or_crossed_quote_is_invalid(bid: float, ask: float):
    assert live_quote_available(bid=bid, ask=ask) is False
