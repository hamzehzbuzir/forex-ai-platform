"""Performance metrics with timeframe-aware annualization when possible."""
from __future__ import annotations
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd


@dataclass
class PerformanceReport:
    n_trades: int
    win_rate: float
    profit_factor: float
    avg_win: float
    avg_loss: float
    expectancy: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    avg_risk_reward: float
    total_return_pct: float
    consistency_score: float

    def to_dict(self):
        return asdict(self)

    def passes_thresholds(
        self, min_trades=100, min_win_rate=0.0, min_profit_factor=1.2,
        max_dd_pct=20.0, min_sharpe=0.5, min_consistency=0.5,
    ) -> tuple[bool, list[str]]:
        """min_trades was raised from 30 to 100 on 2026-09-07, after the
        old bar let two strategies through that had no edge at all.

        carry_trade was approved on AUDUSD with 57 trades over ~14 months
        (PF 1.322) and went live. Re-run on ~4 years it scores PF 0.995
        across 188 trades. The same thing happened on GBPAUD (1.686 ->
        0.995) and EURAUD (2.036 -> 0.990); only AUDJPY survived (1.539
        -> 1.212 over 158 trades). rsi_bollinger_mean_reversion had
        already been retired days earlier for a related reason.

        At 30 trades a profit factor above 2 is comfortably reachable by
        chance, so the gate was certifying noise. 100 is still not a lot
        for a trading edge, but it is enough that a result surviving it
        means something - and every strategy that has actually held up
        here cleared it on several years of data, not one good window.
        """
        failures = []
        if self.n_trades < min_trades:
            failures.append(f"too few trades ({self.n_trades} < {min_trades})")
        if self.win_rate < min_win_rate:
            failures.append(f"win rate too low ({self.win_rate:.2%} < {min_win_rate:.2%})")
        if self.profit_factor < min_profit_factor:
            failures.append(f"profit factor too low ({self.profit_factor:.2f} < {min_profit_factor})")
        if self.max_drawdown_pct > max_dd_pct:
            failures.append(f"drawdown too high ({self.max_drawdown_pct:.2f}% > {max_dd_pct}%)")
        if self.sharpe_ratio < min_sharpe:
            failures.append(f"Sharpe too low ({self.sharpe_ratio:.2f} < {min_sharpe})")
        if self.consistency_score < min_consistency:
            failures.append(f"inconsistent across sub-periods ({self.consistency_score:.2f} < {min_consistency})")
        return len(failures) == 0, failures


def infer_periods_per_year(index) -> float:
    """Infer annualization factor from a regular DatetimeIndex.

    Forex is approximately 24h x 5d/week; using elapsed-time spacing gives a
    practical annualizer without hard-coding H1/M15/M5. Irregular/trade-level
    series falls back to 252 because annualizing per-trade returns is otherwise
    misleading.
    """
    if not isinstance(index, pd.DatetimeIndex) or len(index) < 3:
        return 252.0
    diffs = index.to_series().diff().dropna().dt.total_seconds()
    if len(diffs) == 0:
        return 252.0
    seconds = float(diffs.median())
    if seconds <= 0:
        return 252.0
    # 365.25 elapsed days is preferable to pretending every timeframe has 252 observations.
    return (365.25 * 24 * 3600) / seconds


def compute_performance(
    trades: pd.DataFrame,
    equity_curve: pd.Series,
    periods_per_year: float | None = None,
    n_subperiods: int = 6,
) -> PerformanceReport:
    if trades is None or len(trades) == 0:
        return PerformanceReport(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)

    work = trades.copy()
    work["pnl"] = pd.to_numeric(work["pnl"], errors="coerce").fillna(0.0)
    wins = work.loc[work["pnl"] > 0, "pnl"]
    losses = work.loc[work["pnl"] <= 0, "pnl"]

    win_rate = len(wins) / len(work)
    gross_profit = float(wins.sum())
    gross_loss = float(abs(losses.sum()))
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0.0)
    avg_win = float(wins.mean()) if len(wins) else 0.0
    avg_loss = float(losses.mean()) if len(losses) else 0.0
    expectancy = float(work["pnl"].mean())

    equity = pd.to_numeric(equity_curve, errors="coerce").dropna()
    returns = equity.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    annualizer = float(periods_per_year or infer_periods_per_year(equity.index))
    if len(returns) > 1 and returns.std(ddof=1) > 0:
        sharpe = float(np.sqrt(annualizer) * returns.mean() / returns.std(ddof=1))
        downside = returns[returns < 0]
        sortino = float(np.sqrt(annualizer) * returns.mean() / downside.std(ddof=1)) if len(downside) > 1 and downside.std(ddof=1) > 0 else 0.0
    else:
        sharpe = sortino = 0.0

    running_max = equity.cummax() if len(equity) else pd.Series(dtype=float)
    drawdown = (equity - running_max) / running_max.replace(0, np.nan) if len(equity) else pd.Series(dtype=float)
    max_dd_pct = float(abs(drawdown.min()) * 100) if len(drawdown) else 0.0
    total_return_pct = float((equity.iloc[-1] / equity.iloc[0] - 1) * 100) if len(equity) > 1 and equity.iloc[0] != 0 else 0.0
    calmar = total_return_pct / max_dd_pct if max_dd_pct > 0 else 0.0
    avg_rr = float(pd.to_numeric(work.get("risk_reward", pd.Series(dtype=float)), errors="coerce").mean()) if "risk_reward" in work else 0.0
    if pd.isna(avg_rr):
        avg_rr = 0.0

    if len(work) >= n_subperiods:
        sorted_trades = work.sort_index()
        split_indices = np.array_split(np.arange(len(sorted_trades)), n_subperiods)
        positive_chunks = sum(1 for idx in split_indices if sorted_trades["pnl"].iloc[idx].sum() > 0)
        consistency = positive_chunks / n_subperiods
    else:
        consistency = 1.0 if work["pnl"].sum() > 0 else 0.0

    return PerformanceReport(
        n_trades=len(work), win_rate=round(win_rate, 4),
        profit_factor=round(float(profit_factor), 3) if np.isfinite(profit_factor) else 999.0,
        avg_win=round(avg_win, 2), avg_loss=round(avg_loss, 2), expectancy=round(expectancy, 2),
        max_drawdown_pct=round(max_dd_pct, 2), sharpe_ratio=round(sharpe, 3),
        sortino_ratio=round(sortino, 3), calmar_ratio=round(float(calmar), 3),
        avg_risk_reward=round(avg_rr, 3), total_return_pct=round(total_return_pct, 2),
        consistency_score=round(consistency, 3),
    )
