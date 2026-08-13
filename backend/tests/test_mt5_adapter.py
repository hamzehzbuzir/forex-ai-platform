"""Contract tests for the MetaTrader5 fallback adapter.

The public Linux API runs without the Windows-only MetaTrader5 package, so the
fallback object stands in for it. Service modules build lookup tables from its
constants at import time and guard optional ones with
``getattr(mt5, "NAME", default)``, so both the values and the exception type
are load-bearing.
"""

import pytest

from app.integrations.mt5 import (
    MetaTrader5Unavailable,
    MetaTrader5UnavailableError,
)


@pytest.fixture
def stub() -> MetaTrader5Unavailable:
    return MetaTrader5Unavailable()


def test_calling_an_mt5_function_fails_closed(stub):
    with pytest.raises(MetaTrader5UnavailableError):
        stub.initialize(path=None)

    with pytest.raises(MetaTrader5UnavailableError):
        stub.order_send({})


def test_unavailable_error_is_still_a_runtime_error(stub):
    # Existing handlers catch RuntimeError; that must keep working.
    with pytest.raises(RuntimeError):
        stub.order_send({})


def test_optional_constants_fall_back_through_getattr(stub):
    """``getattr(mt5, name, default)`` only falls back on AttributeError.

    Raising a plain RuntimeError from ``__getattr__`` escaped getattr and
    defeated every defensive default in the order-check paths.
    """
    assert getattr(stub, "NOT_A_REAL_MT5_CONSTANT", 7) == 7


def test_unknown_attribute_raises_attribute_error(stub):
    with pytest.raises(AttributeError):
        getattr(stub, "NOT_A_REAL_MT5_CONSTANT")  # noqa: B009


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # Timeframes above M30 are bit-flagged enums, not minute counts.
        ("TIMEFRAME_M1", 1),
        ("TIMEFRAME_M5", 5),
        ("TIMEFRAME_M15", 15),
        ("TIMEFRAME_M30", 30),
        ("TIMEFRAME_H1", 16385),
        ("TIMEFRAME_H4", 16388),
        ("TIMEFRAME_D1", 16408),
        ("TIMEFRAME_W1", 32769),
        # Account / symbol modes.
        ("ACCOUNT_TRADE_MODE_DEMO", 0),
        ("ACCOUNT_TRADE_MODE_REAL", 2),
        ("SYMBOL_TRADE_MODE_DISABLED", 0),
        ("SYMBOL_TRADE_MODE_FULL", 4),
        ("SYMBOL_TRADE_EXECUTION_MARKET", 2),
        # Order / deal enums.
        ("ORDER_TYPE_BUY", 0),
        ("ORDER_TYPE_SELL", 1),
        ("TRADE_RETCODE_DONE", 10009),
        ("DEAL_TYPE_SELL", 1),
        ("DEAL_ENTRY_OUT", 1),
        ("COPY_TICKS_ALL", -1),
    ],
)
def test_constants_match_the_native_package(stub, name, expected):
    assert getattr(stub, name) == expected


def test_demo_and_real_account_modes_are_distinguishable(stub):
    """A collision here would let a live account read as demo."""
    assert (
        stub.ACCOUNT_TRADE_MODE_DEMO
        != stub.ACCOUNT_TRADE_MODE_REAL
    )


def test_every_constant_the_codebase_reads_is_defined(stub):
    """Names resolved as ``mt5.NAME`` with no default must exist.

    Missing ones used to raise at attribute-access time, turning a lookup
    table built at import into a hard failure.
    """
    required = [
        "ACCOUNT_TRADE_MODE_DEMO",
        "ACCOUNT_TRADE_MODE_REAL",
        "COPY_TICKS_ALL",
        "ORDER_FILLING_FOK",
        "ORDER_FILLING_IOC",
        "ORDER_FILLING_RETURN",
        "ORDER_TIME_GTC",
        "ORDER_TYPE_BUY",
        "ORDER_TYPE_SELL",
        "POSITION_TYPE_BUY",
        "POSITION_TYPE_SELL",
        "SYMBOL_TRADE_EXECUTION_MARKET",
        "SYMBOL_TRADE_MODE_DISABLED",
        "SYMBOL_TRADE_MODE_FULL",
        "TIMEFRAME_D1",
        "TIMEFRAME_H1",
        "TIMEFRAME_H4",
        "TIMEFRAME_M1",
        "TIMEFRAME_M15",
        "TIMEFRAME_M30",
        "TIMEFRAME_M5",
        "TIMEFRAME_W1",
        "TRADE_ACTION_DEAL",
        "TRADE_ACTION_SLTP",
        "TRADE_RETCODE_DONE",
        "TRADE_RETCODE_DONE_PARTIAL",
        "TRADE_RETCODE_PLACED",
    ]

    missing = [
        name
        for name in required
        if not hasattr(stub, name)
    ]

    assert missing == []
