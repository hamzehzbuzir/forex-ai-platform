import pytest

from app.services.instrument_access_policy import (
    gold_account_access_decision,
    is_gold_symbol,
)


@pytest.mark.parametrize(
    "symbol",
    ["XAUUSD", "XAU/USD", "xauusd.a", "GOLD", "GOLDmicro"],
)
def test_gold_symbol_aliases_are_detected(symbol):
    assert is_gold_symbol(symbol) is True


def test_non_gold_instrument_is_not_subject_to_gold_minimum():
    decision = gold_account_access_decision(
        symbol="EURUSD",
        balance=50.0,
        equity=50.0,
        currency="USD",
    )

    assert decision.allowed is True


@pytest.mark.parametrize(
    ("balance", "equity"),
    [(199.99, 500.0), (500.0, 199.99), (199.99, 199.99)],
)
def test_gold_requires_both_balance_and_equity_at_two_hundred(balance, equity):
    decision = gold_account_access_decision(
        symbol="XAUUSD",
        balance=balance,
        equity=equity,
        currency="USD",
    )

    assert decision.allowed is False
    assert decision.reason_code == "GOLD_MINIMUM_ACCOUNT_VALUE"


def test_gold_is_allowed_at_exact_threshold():
    decision = gold_account_access_decision(
        symbol="XAUUSD",
        balance=200.0,
        equity=200.0,
        currency="USD",
    )

    assert decision.allowed is True
