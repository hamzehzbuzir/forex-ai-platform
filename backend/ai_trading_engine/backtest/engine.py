"""Bar-by-bar no-lookahead backtester with execution-cost simulation."""
from __future__ import annotations
from dataclasses import dataclass
import pandas as pd

from ai_trading_engine.indicators.technical import clear_indicator_cache
from ai_trading_engine.strategies.base import Strategy, Direction


@dataclass
class BacktestConfig:
    initial_balance: float = 10_000.0
    spread_pips: float = 1.2
    slippage_pips: float = 0.3
    pip_size: float = 0.0001
    pip_value_per_lot: float = 10.0
    risk_per_trade_pct: float = 1.0
    lot_step: float = 0.01
    volume_min: float = 0.01
    volume_max: float = 100.0
    allow_multiple_open: bool = False
    close_open_trade_at_end: bool = True
    # Both None by default - existing behaviour for every strategy is
    # completely unaffected unless a caller opts in. Together they
    # model a "hit and run" scalp exit (gold_2_zero_reversal, added
    # 2026-08-24): if price reaches early_exit_r_multiple R within
    # max_hold_bars of entry, take that instead of waiting for the
    # full static take_profit; if neither SL nor the early level is
    # hit within the window, close flat at market rather than let the
    # position ride indefinitely.
    max_hold_bars: int | None = None
    early_exit_r_multiple: float | None = None
    # Both None by default - existing behaviour unaffected unless a
    # caller opts in. Added 2026-08-29 for carry-style strategies,
    # whose entire edge is the overnight rollover MT5 itself pays/
    # charges per symbol (symbol_info().swap_long/swap_short, in MT5
    # "points" - convert to this engine's pip convention before
    # passing in: swap_pips = mt5_swap_points / 10 for this account's
    # broker, since 1 pip = 10 points here for every symbol checked).
    # Applied once per calendar day a position stays open (comparing
    # bar dates), so a weekend gap between Friday's last bar and
    # Monday's first correctly charges/credits multiple days at once -
    # note this does NOT model the standard "triple swap Wednesday"
    # convention real brokers use to account for weekend settlement,
    # a known simplification.
    swap_pips_long: float | None = None
    swap_pips_short: float | None = None


class BacktestEngine:
    def __init__(self, config: BacktestConfig):
        self.cfg = config

    def run(
        self,
        df: pd.DataFrame,
        strategy: Strategy,
        symbol: str,
        trade_start_time: pd.Timestamp | None = None,
    ) -> dict:
        cfg = self.cfg
        balance = cfg.initial_balance
        equity_points: list[tuple] = []
        trades: list[dict] = []
        open_trade = None
        spread = cfg.spread_pips * cfg.pip_size
        slippage = cfg.slippage_pips * cfg.pip_size
        min_bars = strategy.min_bars_required

        for i in range(min_bars, len(df)):
            # `window` is a fresh, growing slice every iteration, so a
            # cache entry from the previous bar is never reusable - clear
            # it here rather than let indicator caching pin every past
            # window's Series in memory for the whole backtest.
            clear_indicator_cache()
            window = df.iloc[: i + 1]
            bar = df.iloc[i]

            if open_trade is not None:
                self._accrue_swap(open_trade, bar, cfg)
                exit_price, exit_reason = self._check_exit(open_trade, bar, cfg, i)
                if exit_price is not None:
                    pnl = self._close_trade(open_trade, exit_price, cfg)
                    balance += pnl
                    trades.append({
                        **open_trade, "exit_price": exit_price, "exit_reason": exit_reason,
                        "exit_time": bar.name, "pnl": pnl, "balance_after": balance,
                    })
                    open_trade = None

            equity_points.append((window.index[-1], balance))
            if open_trade is not None and not cfg.allow_multiple_open:
                continue
            if trade_start_time is not None and pd.Timestamp(bar.name) < pd.Timestamp(trade_start_time):
                continue

            signal = strategy.generate_signal(window, symbol)
            if signal is None:
                continue

            entry_price = signal.entry_price + (slippage if signal.direction == Direction.LONG else -slippage)
            entry_price += spread / 2 if signal.direction == Direction.LONG else -spread / 2
            risk_amount = balance * (cfg.risk_per_trade_pct / 100.0)
            stop_distance = abs(entry_price - signal.stop_loss)
            if stop_distance <= 0:
                continue
            stop_pips = stop_distance / cfg.pip_size
            raw_lots = risk_amount / (stop_pips * cfg.pip_value_per_lot) if stop_pips > 0 else 0.0
            lots = max(cfg.volume_min, round(raw_lots / cfg.lot_step) * cfg.lot_step)
            lots = min(lots, cfg.volume_max)

            open_trade = {
                "symbol": symbol, "strategy": signal.strategy_name,
                "direction": signal.direction.value, "entry_price": entry_price,
                "stop_loss": signal.stop_loss, "take_profit": signal.take_profit,
                "entry_time": bar.name, "lots": lots, "risk_reward": signal.risk_reward,
                "setup_reason": signal.setup_reason, "ai_confidence": signal.raw_score,
                "meta": signal.meta, "entry_bar_index": i, "risk_distance": stop_distance,
                "swap_accrued": 0.0, "last_swap_date": pd.Timestamp(bar.name).date(),
            }

        # Don't silently discard the final open position. This exit is clearly
        # tagged so promotion reports can distinguish it from SL/TP exits.
        if open_trade is not None and cfg.close_open_trade_at_end and len(df):
            last_bar = df.iloc[-1]
            exit_price = float(last_bar["close"])
            pnl = self._close_trade(open_trade, exit_price, cfg)
            balance += pnl
            trades.append({
                **open_trade, "exit_price": exit_price, "exit_reason": "end_of_test",
                "exit_time": last_bar.name, "pnl": pnl, "balance_after": balance,
            })
            if equity_points:
                equity_points[-1] = (equity_points[-1][0], balance)

        equity_curve = pd.Series(
            [p[1] for p in equity_points], index=[p[0] for p in equity_points], name="equity", dtype=float
        )
        trades_df = pd.DataFrame(trades)
        if len(trades_df):
            trades_df = trades_df.set_index("entry_time")
        return {"trades": trades_df, "equity_curve": equity_curve, "final_balance": balance}

    @staticmethod
    def _check_exit(trade: dict, bar: pd.Series, cfg: "BacktestConfig | None" = None, bar_index: int | None = None):
        # If both SL and TP occur in one OHLC bar, choose SL first. This is a
        # conservative convention when tick sequencing is unavailable.
        long = trade["direction"] == "long"
        sign = 1 if long else -1

        if long:
            if bar["low"] <= trade["stop_loss"]:
                return trade["stop_loss"], "stop_loss"
        else:
            if bar["high"] >= trade["stop_loss"]:
                return trade["stop_loss"], "stop_loss"

        # Opt-in "hit and run" early exit (see BacktestConfig docstring):
        # bank early_exit_r_multiple R the moment it's touched, instead of
        # waiting for the full static take_profit.
        if cfg is not None and cfg.early_exit_r_multiple is not None:
            risk_distance = trade.get("risk_distance")
            if risk_distance:
                early_price = trade["entry_price"] + sign * cfg.early_exit_r_multiple * risk_distance
                touched = bar["high"] >= early_price if long else bar["low"] <= early_price
                if touched:
                    return early_price, "early_take_profit"

        if long:
            if bar["high"] >= trade["take_profit"]:
                return trade["take_profit"], "take_profit"
        else:
            if bar["low"] <= trade["take_profit"]:
                return trade["take_profit"], "take_profit"

        # Opt-in max hold time: refuse to let a "hit and run" scalp ride
        # indefinitely if it hasn't hit SL or an early/static target yet.
        if (
            cfg is not None and cfg.max_hold_bars is not None
            and bar_index is not None and "entry_bar_index" in trade
            and (bar_index - trade["entry_bar_index"]) >= cfg.max_hold_bars
        ):
            return float(bar["close"]), "time_stop"

        return None, None

    @staticmethod
    def _accrue_swap(trade: dict, bar: pd.Series, cfg: BacktestConfig) -> None:
        """Opt-in (see BacktestConfig.swap_pips_long/short docstring).
        Charges/credits once per calendar day crossed since the last
        accrual, so a Friday-close-to-Monday-open gap correctly applies
        multiple days at once."""
        if cfg.swap_pips_long is None and cfg.swap_pips_short is None:
            return
        swap_pips = cfg.swap_pips_long if trade["direction"] == "long" else cfg.swap_pips_short
        if not swap_pips:
            return
        current_date = pd.Timestamp(bar.name).date()
        days_passed = (current_date - trade["last_swap_date"]).days
        if days_passed <= 0:
            return
        trade["swap_accrued"] += swap_pips * cfg.pip_value_per_lot * trade["lots"] * days_passed
        trade["last_swap_date"] = current_date

    @staticmethod
    def _close_trade(trade: dict, exit_price: float, cfg: BacktestConfig) -> float:
        direction_mult = 1 if trade["direction"] == "long" else -1
        price_diff = (exit_price - trade["entry_price"]) * direction_mult
        pips = price_diff / cfg.pip_size
        return float(pips * cfg.pip_value_per_lot * trade["lots"] + trade.get("swap_accrued", 0.0))
