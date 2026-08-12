"""Expanding-window walk-forward validation with clean OOS trade boundaries."""
from __future__ import annotations
from dataclasses import dataclass
import pandas as pd

from ai_trading_engine.backtest.engine import BacktestEngine, BacktestConfig
from ai_trading_engine.backtest.metrics import compute_performance, PerformanceReport
from ai_trading_engine.strategies.base import Strategy


@dataclass
class WindowResult:
    window_index: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    in_sample: PerformanceReport
    out_of_sample: PerformanceReport


@dataclass
class WalkForwardReport:
    strategy_name: str
    symbol: str
    windows: list[WindowResult]
    passed: bool
    reasons: list[str]

    @property
    def oos_pass_rate(self) -> float:
        if not self.windows:
            return 0.0
        return sum(1 for w in self.windows if w.out_of_sample.passes_thresholds()[0]) / len(self.windows)

    @property
    def avg_sharpe_decay(self) -> float:
        decays = []
        for w in self.windows:
            if w.in_sample.sharpe_ratio > 0:
                decays.append(1 - (w.out_of_sample.sharpe_ratio / w.in_sample.sharpe_ratio))
        return sum(decays) / len(decays) if decays else 1.0


def walk_forward_validate(
    df: pd.DataFrame,
    strategy: Strategy,
    symbol: str,
    n_windows: int = 6,
    backtest_cfg: BacktestConfig | None = None,
    min_oos_pass_rate: float = 0.6,
    max_avg_sharpe_decay: float = 0.6,
) -> WalkForwardReport:
    engine = BacktestEngine(backtest_cfg or BacktestConfig())
    total = len(df)
    block = total // (n_windows + 1)
    windows: list[WindowResult] = []

    if block < strategy.min_bars_required:
        return WalkForwardReport(strategy.name, symbol, [], False, ["insufficient data for requested walk-forward windows"])

    for w in range(n_windows):
        train_end_idx = block * (w + 1)
        test_end_idx = block * (w + 2) if w < n_windows - 1 else total
        train_df = df.iloc[:train_end_idx]
        test_df = df.iloc[train_end_idx:test_end_idx]
        if len(test_df) == 0:
            continue
        context_start = max(0, train_end_idx - strategy.min_bars_required)
        test_with_context = df.iloc[context_start:test_end_idx]

        train_result = engine.run(train_df, strategy, symbol)
        test_result = engine.run(test_with_context, strategy, symbol, trade_start_time=test_df.index[0])
        in_sample = compute_performance(train_result["trades"], train_result["equity_curve"])
        out_sample = compute_performance(test_result["trades"], test_result["equity_curve"])
        windows.append(WindowResult(
            w, train_df.index[0], train_df.index[-1], test_df.index[0], test_df.index[-1], in_sample, out_sample
        ))

    if not windows:
        return WalkForwardReport(strategy.name, symbol, [], False, ["no valid walk-forward windows"])

    report = WalkForwardReport(strategy.name, symbol, windows, True, [])
    if report.oos_pass_rate < min_oos_pass_rate:
        report.passed = False
        report.reasons.append(f"OOS pass rate {report.oos_pass_rate:.0%} below {min_oos_pass_rate:.0%}")
    if report.avg_sharpe_decay > max_avg_sharpe_decay:
        report.passed = False
        report.reasons.append(f"average Sharpe decay {report.avg_sharpe_decay:.0%} exceeds {max_avg_sharpe_decay:.0%}")
    return report
