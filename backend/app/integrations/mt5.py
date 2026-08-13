"""Optional MetaTrader 5 import for cross-platform API deployments.

The official MetaTrader5 Python package is Windows-only.  Keeping the import
behind this adapter lets the public Linux API start with MT5 disabled while the
dedicated Windows trading worker continues to use the real package.

The constant values below mirror the native package exactly.  Several service
modules build lookup tables from them at import time, and the test suite
monkeypatches this object to exercise the order-safety paths on hosts without
MetaTrader 5, so a wrong value here silently changes behaviour rather than
failing loudly.
"""

from typing import Any


class MetaTrader5UnavailableError(RuntimeError, AttributeError):
    """Raised when MT5 functionality is used without the native package.

    Deliberately both a ``RuntimeError`` and an ``AttributeError``.  Callers
    that guard optional constants with ``getattr(mt5, "NAME", default)`` rely
    on ``AttributeError`` to fall back to their default -- a plain
    ``RuntimeError`` escapes ``getattr`` and defeats that pattern -- while
    existing ``except RuntimeError`` handlers keep working unchanged.
    """


#: Every native entry point the codebase calls. These are exposed as attributes
#: that raise when *invoked* rather than when *read*, so that fail-closed
#: behaviour is preserved while the order-safety tests can still monkeypatch
#: them on hosts without MetaTrader 5.
_MT5_FUNCTIONS = (
    "account_info",
    "copy_rates_from",
    "copy_rates_from_pos",
    "copy_rates_range",
    "copy_ticks_range",
    "history_deals_get",
    "initialize",
    "last_error",
    "order_check",
    "order_send",
    "orders_get",
    "positions_get",
    "shutdown",
    "symbol_info",
    "symbol_info_tick",
    "symbol_select",
    "symbols_get",
    "terminal_info",
)


class MetaTrader5Unavailable:
    """Fail closed if MT5 functionality is called without the native package."""

    def __init__(self) -> None:
        for function_name in _MT5_FUNCTIONS:
            setattr(
                self,
                function_name,
                self._unavailable_callable(function_name),
            )

    @staticmethod
    def _unavailable_callable(name: str) -> Any:
        def _unavailable(*_args: Any, **_kwargs: Any) -> Any:
            raise MetaTrader5UnavailableError(
                f"MetaTrader5.{name}() is unavailable on this host. Enable "
                "the dedicated Windows trading worker before calling MT5 "
                "operations."
            )

        _unavailable.__name__ = name
        return _unavailable

    # --- Timeframes -----------------------------------------------------
    # Note: these are opaque MT5 enum values, NOT minute counts. H1 and above
    # are bit-flagged (0x4000 | hours), so H1 is 16385 rather than 60.
    TIMEFRAME_M1 = 1
    TIMEFRAME_M2 = 2
    TIMEFRAME_M3 = 3
    TIMEFRAME_M4 = 4
    TIMEFRAME_M5 = 5
    TIMEFRAME_M6 = 6
    TIMEFRAME_M10 = 10
    TIMEFRAME_M12 = 12
    TIMEFRAME_M15 = 15
    TIMEFRAME_M20 = 20
    TIMEFRAME_M30 = 30
    TIMEFRAME_H1 = 16385
    TIMEFRAME_H2 = 16386
    TIMEFRAME_H3 = 16387
    TIMEFRAME_H4 = 16388
    TIMEFRAME_H6 = 16390
    TIMEFRAME_H8 = 16392
    TIMEFRAME_H12 = 16396
    TIMEFRAME_D1 = 16408
    TIMEFRAME_W1 = 32769
    TIMEFRAME_MN1 = 49153

    # --- Account --------------------------------------------------------
    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_TRADE_MODE_CONTEST = 1
    ACCOUNT_TRADE_MODE_REAL = 2

    # --- Symbol trade mode / execution ----------------------------------
    SYMBOL_TRADE_MODE_DISABLED = 0
    SYMBOL_TRADE_MODE_LONGONLY = 1
    SYMBOL_TRADE_MODE_SHORTONLY = 2
    SYMBOL_TRADE_MODE_CLOSEONLY = 3
    SYMBOL_TRADE_MODE_FULL = 4

    SYMBOL_TRADE_EXECUTION_REQUEST = 0
    SYMBOL_TRADE_EXECUTION_INSTANT = 1
    SYMBOL_TRADE_EXECUTION_MARKET = 2
    SYMBOL_TRADE_EXECUTION_EXCHANGE = 3

    # Symbol-advertised filling capability flags (bit mask).
    SYMBOL_FILLING_FOK = 1
    SYMBOL_FILLING_IOC = 2

    # Symbol-allowed order type flags (bit mask).
    SYMBOL_ORDER_MARKET = 1
    SYMBOL_ORDER_LIMIT = 2
    SYMBOL_ORDER_STOP = 4
    SYMBOL_ORDER_STOP_LIMIT = 8
    SYMBOL_ORDER_SL = 16
    SYMBOL_ORDER_TP = 32
    SYMBOL_ORDER_CLOSEBY = 64

    # --- Orders ---------------------------------------------------------
    ORDER_FILLING_FOK = 0
    ORDER_FILLING_IOC = 1
    ORDER_FILLING_RETURN = 2
    ORDER_TIME_GTC = 0
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1

    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1

    TRADE_ACTION_DEAL = 1
    TRADE_ACTION_SLTP = 6

    TRADE_RETCODE_PLACED = 10008
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_NO_CHANGES = 10025

    # --- Deals ----------------------------------------------------------
    DEAL_TYPE_BUY = 0
    DEAL_TYPE_SELL = 1

    DEAL_ENTRY_IN = 0
    DEAL_ENTRY_OUT = 1
    DEAL_ENTRY_INOUT = 2
    DEAL_ENTRY_OUT_BY = 3

    # --- Tick copying ---------------------------------------------------
    COPY_TICKS_ALL = -1
    COPY_TICKS_INFO = 1
    COPY_TICKS_TRADE = 2

    def __getattr__(self, name: str) -> Any:
        raise MetaTrader5UnavailableError(
            f"MetaTrader5.{name} is unavailable on this host. Enable the "
            "dedicated Windows trading worker before calling MT5 operations."
        )


try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = MetaTrader5Unavailable()


__all__ = [
    "MetaTrader5Unavailable",
    "MetaTrader5UnavailableError",
    "mt5",
]
