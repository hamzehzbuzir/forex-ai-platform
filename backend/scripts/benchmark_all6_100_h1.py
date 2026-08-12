from __future__ import annotations

import sys
import os
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import MetaTrader5 as mt5
import pandas as pd

from ai_trading_engine.backtest.engine import (
    BacktestConfig,
    BacktestEngine,
)

from ai_trading_engine.backtest.metrics import (
    compute_performance,
)

from ai_trading_engine.market_condition.regime_classifier import (
    RegimeClassifier,
)

from ai_trading_engine.strategies import (
    STRATEGY_REGISTRY,
)

from ai_trading_engine.strategies.base import (
    Strategy,
)


SYMBOL = "GBPUSD"

# Actual evaluation window.
EVALUATION_BARS = 100

# Extra history is REQUIRED for indicator warm-up.
H1_HISTORY = 800
H4_HISTORY = 300

TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)


def rates_to_frame(rates) -> pd.DataFrame:

    frame = pd.DataFrame(rates)

    if frame.empty:
        raise RuntimeError(
            "MT5 returned no candles."
        )

    frame["timestamp"] = pd.to_datetime(
        frame["time"],
        unit="s",
        utc=True,
    )

    frame["volume"] = frame[
        "tick_volume"
    ].astype(float)

    frame = (
        frame
        .set_index("timestamp")
        .sort_index()
    )

    return frame[
        [
            "open",
            "high",
            "low",
            "close",
            "volume",
        ]
    ].astype(float)


def load_history():

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):

        code, message = mt5.last_error()

        raise RuntimeError(
            f"MT5 initialization failed: "
            f"{code} - {message}"
        )

    try:

        terminal = mt5.terminal_info()
        account = mt5.account_info()

        if terminal is None:
            raise RuntimeError(
                "MT5 terminal info unavailable."
            )

        if not terminal.connected:
            raise RuntimeError(
                "MT5 terminal is not connected."
            )

        if account is None:
            raise RuntimeError(
                "No MT5 account is logged in."
            )

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):
            raise RuntimeError(
                f"Could not select {SYMBOL}."
            )

        h1_rates = mt5.copy_rates_from_pos(
            SYMBOL,
            mt5.TIMEFRAME_H1,
            1,
            H1_HISTORY,
        )

        h4_rates = mt5.copy_rates_from_pos(
            SYMBOL,
            mt5.TIMEFRAME_H4,
            1,
            H4_HISTORY,
        )

        if h1_rates is None:
            raise RuntimeError(
                "Could not load H1 candles."
            )

        if h4_rates is None:
            raise RuntimeError(
                "Could not load H4 candles."
            )

        h1 = rates_to_frame(
            h1_rates
        )

        h4 = rates_to_frame(
            h4_rates
        )

        if len(h1) < H1_HISTORY:
            raise RuntimeError(
                f"Need {H1_HISTORY} H1 bars; "
                f"received {len(h1)}."
            )

        if len(h4) < 120:
            raise RuntimeError(
                "Not enough H4 history."
            )

        print(
            "MT5 Account : "
            f"****{str(account.login)[-4:]}"
        )

        print(
            "Server      : "
            f"{account.server}"
        )

        print(
            "H1 loaded   : "
            f"{len(h1):,}"
        )

        print(
            "H4 loaded   : "
            f"{len(h4):,}"
        )

        return h1, h4

    finally:
        mt5.shutdown()


class LiveLikeBenchmarkStrategy(
    Strategy
):
    """
    Makes every strategy use the same live-like rules:

    - No trade before evaluation window.
    - Market regime suitability is respected.
    - Strategy #6 gets historical H4 context.
    - No future H4 candle is visible.
    """

    def __init__(
        self,
        strategy: Strategy,
        *,
        h4: pd.DataFrame,
        evaluation_start: pd.Timestamp,
    ) -> None:

        self.strategy = strategy

        self.name = strategy.name

        self.suitable_regimes = (
            strategy.suitable_regimes
        )

        self.regime_classifier = (
            RegimeClassifier()
        )

        self.min_bars_required = max(
            strategy.min_bars_required,
            self.regime_classifier.lookback,
        )

        self.h4 = h4.sort_index()

        self.h4_close_times = (
            self.h4.index
            + pd.Timedelta(hours=4)
        )

        self.evaluation_start = (
            evaluation_start
        )


    def generate_signal(
        self,
        df: pd.DataFrame,
        symbol: str,
    ):

        if not self.validate_data(df):
            return None

        current_bar = pd.Timestamp(
            df.index[-1]
        )

        # Warm-up history cannot create trades.
        if current_bar < self.evaluation_start:
            return None


        regime = (
            self.regime_classifier.classify(
                df
            )
        )

        if (
            regime.regime
            not in self.suitable_regimes
        ):
            return None


        contextual_generator = getattr(
            self.strategy,
            "generate_signal_with_context",
            None,
        )

        if not callable(
            contextual_generator
        ):

            return self.strategy.generate_signal(
                df,
                symbol,
            )


        # H1 timestamp is bar OPEN.
        # It becomes closed one hour later.
        h1_close_time = (
            current_bar
            + pd.Timedelta(hours=1)
        )


        # Only H4 candles already CLOSED at
        # this historical decision point.
        context_end = (
            self.h4_close_times.searchsorted(
                h1_close_time,
                side="right",
            )
        )

        h4_context = self.h4.iloc[
            :context_end
        ]


        if len(h4_context) < 105:
            return None


        return contextual_generator(
            df,
            symbol,
            context_candles={
                "H4": h4_context,
            },
        )


def safe_number(value):

    try:
        value = float(value)

        if pd.isna(value):
            return None

        if value == float("inf"):
            return 999999.0

        if value == float("-inf"):
            return -999999.0

        return value

    except Exception:
        return None


def run_strategy(
    name: str,
    strategy_class,
    h1: pd.DataFrame,
    h4: pd.DataFrame,
    evaluation_start: pd.Timestamp,
):

    strategy = strategy_class()

    wrapped = LiveLikeBenchmarkStrategy(
        strategy,
        h4=h4,
        evaluation_start=evaluation_start,
    )

    config = BacktestConfig(
        initial_balance=3000.0,

        spread_pips=1.2,
        slippage_pips=0.3,

        pip_size=0.0001,
        pip_value_per_lot=10.0,

        risk_per_trade_pct=0.25,

        lot_step=0.01,
        volume_min=0.01,
        volume_max=100.0,

        allow_multiple_open=False,

        close_open_trade_at_end=True,
    )

    engine = BacktestEngine(
        config
    )

    started = time.perf_counter()

    result = engine.run(
        h1,
        wrapped,
        SYMBOL,
    )

    runtime = (
        time.perf_counter()
        - started
    )

    trades = result["trades"]

    report = compute_performance(
        trades,
        result["equity_curve"],
    )


    n_trades = int(
        report.n_trades
    )

    pf = safe_number(
        report.profit_factor
    )

    expectancy = safe_number(
        report.expectancy
    )

    total_return = safe_number(
        report.total_return_pct
    )

    max_dd = safe_number(
        report.max_drawdown_pct
    )

    sharpe = safe_number(
        report.sharpe_ratio
    )

    win_rate = safe_number(
        report.win_rate
    )


    # ============================================
    # QUICK 100-BAR GATE
    #
    # This is NOT production validation.
    # ============================================

    failures = []

    if n_trades < 3:
        failures.append(
            "fewer than 3 trades"
        )

    if pf is None or pf <= 1.0:
        failures.append(
            "profit factor <= 1.0"
        )

    if (
        expectancy is None
        or expectancy <= 0.0
    ):
        failures.append(
            "expectancy <= 0"
        )

    if (
        total_return is None
        or total_return <= 0.0
    ):
        failures.append(
            "return <= 0"
        )

    if (
        max_dd is not None
        and max_dd > 10.0
    ):
        failures.append(
            "drawdown > 10%"
        )


    quick_pass = (
        len(failures) == 0
    )


    return {
        "strategy": name,

        "trades": n_trades,

        "win_rate_pct": (
            None
            if win_rate is None
            else win_rate * 100.0
        ),

        "profit_factor": pf,

        "expectancy": expectancy,

        "max_drawdown_pct": max_dd,

        "sharpe": sharpe,

        "total_return_pct": (
            total_return
        ),

        "final_balance": float(
            result["final_balance"]
        ),

        "quick_pass": quick_pass,

        "failures": failures,

        "runtime_seconds": runtime,
    }


def main():

    print("")
    print(
        "============================================"
    )

    print(
        " ALL 6 STRATEGIES - 100 H1 BENCHMARK"
    )

    print(
        "============================================"
    )

    h1, h4 = load_history()


    evaluation_start = (
        h1.index[-EVALUATION_BARS]
    )

    evaluation_end = (
        h1.index[-1]
    )


    print("")
    print(
        "ACTUAL EVALUATION WINDOW"
    )

    print(
        "From:",
        evaluation_start.isoformat(),
    )

    print(
        "To  :",
        evaluation_end.isoformat(),
    )

    print(
        "Bars:",
        EVALUATION_BARS,
    )

    print("")
    print(
        "Warm-up bars are NOT allowed "
        "to create trades."
    )


    rows = []


    for index, (
        name,
        strategy_class,
    ) in enumerate(
        sorted(
            STRATEGY_REGISTRY.items()
        ),
        start=1,
    ):

        print("")
        print(
            f"[{index}/"
            f"{len(STRATEGY_REGISTRY)}] "
            f"{name}"
        )

        try:

            row = run_strategy(
                name,
                strategy_class,
                h1,
                h4,
                evaluation_start,
            )

            rows.append(
                row
            )

            print(
                "Trades:",
                row["trades"],
                "| PF:",
                row["profit_factor"],
                "| Return:",
                row["total_return_pct"],
                "| Quick Pass:",
                row["quick_pass"],
            )

        except Exception as exc:

            print(
                "FAILED:",
                repr(exc),
            )

            rows.append(
                {
                    "strategy": name,
                    "trades": 0,
                    "win_rate_pct": None,
                    "profit_factor": None,
                    "expectancy": None,
                    "max_drawdown_pct": None,
                    "sharpe": None,
                    "total_return_pct": None,
                    "final_balance": None,
                    "quick_pass": False,
                    "failures": [
                        repr(exc)
                    ],
                    "runtime_seconds": 0.0,
                }
            )


    # ============================================
    # Ranking
    #
    # Quick-pass first.
    # Then PF, expectancy and return.
    # ============================================

    ranking = sorted(
        rows,
        key=lambda x: (
            bool(x["quick_pass"]),
            x["profit_factor"]
            if x["profit_factor"] is not None
            else -999999.0,
            x["expectancy"]
            if x["expectancy"] is not None
            else -999999.0,
            x["total_return_pct"]
            if x["total_return_pct"] is not None
            else -999999.0,
        ),
        reverse=True,
    )


    print("")
    print(
        "============================================"
    )

    print(
        " 100-H1 QUICK PERFORMANCE RANKING"
    )

    print(
        "============================================"
    )


    table = pd.DataFrame(
        ranking
    )

    display = table[
        [
            "strategy",
            "trades",
            "win_rate_pct",
            "profit_factor",
            "expectancy",
            "max_drawdown_pct",
            "sharpe",
            "total_return_pct",
            "final_balance",
            "quick_pass",
        ]
    ].copy()

    display.insert(
        0,
        "rank",
        range(
            1,
            len(display) + 1,
        ),
    )

    print(
        display.to_string(
            index=False
        )
    )


    print("")
    print(
        "============================================"
    )

    print(
        " QUICK PASS / FAIL"
    )

    print(
        "============================================"
    )


    for rank, row in enumerate(
        ranking,
        start=1,
    ):

        status = (
            "PASS"
            if row["quick_pass"]
            else "FAIL"
        )

        print(
            f"#{rank} "
            f"{row['strategy']} "
            f"= {status}"
        )

        if not row["quick_pass"]:

            for reason in row[
                "failures"
            ]:

                print(
                    "   -",
                    reason,
                )


    # ============================================
    # Save report
    # ============================================

    out = Path(
        "data/backtests"
    )

    out.mkdir(
        parents=True,
        exist_ok=True,
    )

    stamp = pd.Timestamp.now(
        tz="UTC"
    ).strftime(
        "%Y%m%d-%H%M%S"
    )

    csv_path = (
        out
        / (
            "all6_gbpusd_h1_"
            f"100bars_{stamp}.csv"
        )
    )

    json_path = (
        out
        / (
            "all6_gbpusd_h1_"
            f"100bars_{stamp}.json"
        )
    )


    display.to_csv(
        csv_path,
        index=False,
    )

    json_path.write_text(
        json.dumps(
            {
                "symbol": SYMBOL,

                "timeframe": "H1",

                "evaluation_bars": (
                    EVALUATION_BARS
                ),

                "evaluation_start": (
                    evaluation_start.isoformat()
                ),

                "evaluation_end": (
                    evaluation_end.isoformat()
                ),

                "ranking": ranking,

                "warning": (
                    "100 bars is a QUICK test only, "
                    "not strategy validation."
                ),
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )


    print("")
    print(
        "Saved:"
    )

    print(
        csv_path
    )

    print(
        json_path
    )


    print("")
    print(
        "IMPORTANT:"
    )

    print(
        "100 H1 candles is NOT enough "
        "for Standard/Pro/Ultimate assignment."
    )

    print(
        "The winner must later pass "
        "10K+, out-of-sample, walk-forward "
        "and demo forward testing."
    )


    print("")
    print(
        "NO DATABASE CHANGE."
    )

    print(
        "NO ORDER_CHECK."
    )

    print(
        "NO ORDER_SEND."
    )

    print(
        "NO TRADE."
    )


if __name__ == "__main__":
    main()
