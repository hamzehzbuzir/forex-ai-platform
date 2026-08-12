"""Optional MetaTrader 5 import for cross-platform API deployments.

The official MetaTrader5 Python package is Windows-only.  Keeping the import
behind this adapter lets the public Linux API start with MT5 disabled while the
dedicated Windows trading worker continues to use the real package.
"""

from typing import Any


class MetaTrader5Unavailable:
    """Fail closed if MT5 functionality is called without the native package."""

    # Constants are evaluated while some service modules are imported.
    TIMEFRAME_M1 = 1
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    TIMEFRAME_M30 = 30
    TIMEFRAME_H1 = 60
    TIMEFRAME_H4 = 240
    TIMEFRAME_D1 = 1440

    ACCOUNT_TRADE_MODE_DEMO = 0
    SYMBOL_TRADE_MODE_DISABLED = 0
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
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_DONE_PARTIAL = 10010
    TRADE_RETCODE_PLACED = 10008

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(
            "MetaTrader5 is unavailable on this host. Enable the dedicated "
            "Windows trading worker before calling MT5 operations."
        )


try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = MetaTrader5Unavailable()


__all__ = ["MetaTrader5Unavailable", "mt5"]
