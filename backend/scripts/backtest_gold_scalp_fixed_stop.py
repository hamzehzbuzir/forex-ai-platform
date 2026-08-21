"""Backtest gold_scalp_video_strategy the way it ACTUALLY trades live -
direction/entry from build_signals(), but stop/target overridden to the
runner's fixed $3.00 / 2:1 rule (precision_sl_tp.py GOLD_SCALP_*), not
the strategy class's own ATR-based numbers. Read-only MT5 history only.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

import MetaTrader5 as mt5
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from ai_trading_engine.backtest.metrics import compute_performance
from ai_trading_engine.strategies.base import Direction, Signal, Strategy
from app.strategies.xau_ema_rsi_atr_scalper import build_signals

GOLD_SCALP_STOP_PRICE_DISTANCE = 3.00
GOLD_SCALP_RISK_REWARD = 2.00

COUNT = 8_000
TIMEFRAME = mt5.TIMEFRAME_M5
TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)


class GoldScalpLiveFixedStop(Strategy):
    """Mirrors what actually executes: signal direction from
    build_signals(), stop/target from the runner's fixed-$ rule (or a
    market-range-based variant, for comparison)."""

    name = "gold_scalp_video_strategy_live_fixed_stop"
    min_bars_required = 50

    def __init__(self, range_mult: float | None = None, min_stop: float = 2.0):
        # range_mult=None reproduces the live fixed $3 rule exactly.
        # range_mult=X uses X * median(last-40-candle range) instead,
        # floored at min_stop - the same _median_range() basis the
        # runner's precision layer already computes for other checks.
        self.range_mult = range_mult
        self.min_stop = min_stop

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None
        signals = build_signals(df)
        latest = signals.iloc[-1]
        direction_value = int(latest["signal"])
        if direction_value not in {-1, 1}:
            return None
        entry = float(latest["close"])
        if entry <= 0.0:
            return None
        direction = Direction.LONG if direction_value == 1 else Direction.SHORT

        if self.range_mult is None:
            stop_distance = GOLD_SCALP_STOP_PRICE_DISTANCE
        else:
            median_range = (df["high"] - df["low"]).tail(40).median()
            stop_distance = max(self.min_stop, self.range_mult * float(median_range))

        target_distance = stop_distance * GOLD_SCALP_RISK_REWARD
        if direction is Direction.LONG:
            stop, target = entry - stop_distance, entry + target_distance
        else:
            stop, target = entry + stop_distance, entry - target_distance
        return Signal(direction, entry, stop, target, self.name,
                       "XAU M5 EMA/RSI/ATR, live stop rule", raw_score=0.65)


def rates_to_frame(rates) -> pd.DataFrame:
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    frame = frame.set_index("timestamp").sort_index()
    return frame[["open", "high", "low", "close"]].astype(float)


CANDIDATES = [
    ("fixed $3 (live today)", None),
    ("2x median range", 2.0),
    ("3x median range", 3.0),
    ("4x median range", 4.0),
]


def main():
    if not mt5.initialize(path=TERMINAL_PATH):
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select("XAUUSD", True)
        rates = mt5.copy_rates_from_pos("XAUUSD", TIMEFRAME, 1, COUNT)
        df = rates_to_frame(rates)
    finally:
        mt5.shutdown()

    print(f"XAUUSD M5 - {len(df):,} candles ({df.index[0]} -> {df.index[-1]})")

    config = BacktestConfig(
        initial_balance=3_000.0,
        spread_pips=2.0,          # ~$0.20 gold spread expressed in pip_size units below
        slippage_pips=0.5,
        pip_size=0.10,            # gold "pip" convention used elsewhere in this codebase
        pip_value_per_lot=10.0,   # 100oz/lot * $0.10 move = $10/pip per standard lot
        risk_per_trade_pct=0.25,
        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        allow_multiple_open=False,
        close_open_trade_at_end=True,
    )

    for label, range_mult in CANDIDATES:
        engine = BacktestEngine(config)
        strategy = GoldScalpLiveFixedStop(range_mult=range_mult)
        result = engine.run(df, strategy, "XAUUSD")
        trades = result["trades"]
        report = compute_performance(trades, result["equity_curve"])
        exit_counts = trades["exit_reason"].value_counts().to_dict() if len(trades) else {}

        print(f"\n--- {label} ---")
        print(f"Trades       : {report.n_trades}")
        print(f"Win Rate     : {report.win_rate * 100:.2f}%")
        print(f"Profit Factor: {report.profit_factor}")
        print(f"Expectancy   : ${report.expectancy:.2f}")
        print(f"Max Drawdown : {report.max_drawdown_pct:.2f}%")
        print(f"Total Return : {report.total_return_pct:.2f}%")
        print(f"Final Balance: ${result['final_balance']:.2f}")
        print(f"TP/SL/EOT    : {exit_counts.get('take_profit', 0)}/"
              f"{exit_counts.get('stop_loss', 0)}/{exit_counts.get('end_of_test', 0)}")

    print("\nNO DATABASE CHANGE. NO ORDER_CHECK. NO ORDER_SEND. NO TRADE.")


if __name__ == "__main__":
    main()
