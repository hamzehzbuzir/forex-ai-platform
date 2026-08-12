from __future__ import annotations

import json
import os
import time
from pathlib import Path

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
from ai_trading_engine.strategies.base import (
    Strategy,
)
from ai_trading_engine.strategies.adaptive_multi_timeframe_breakout import (
    AdaptiveMultiTimeframeBreakout,
)


SYMBOL = "GBPUSD"

PRIMARY_COUNT = 10_000
H4_CONTEXT_COUNT = 3_000

TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)


def rates_to_frame(
    rates,
) -> pd.DataFrame:

    frame = pd.DataFrame(rates)

    if frame.empty:
        raise RuntimeError(
            "MT5 returned no historical candles."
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


def load_mt5_history():

    print("")
    print("Connecting to MT5 read-only history...")

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):
        code, message = mt5.last_error()

        raise RuntimeError(
            f"MT5 initialize failed: "
            f"{code} - {message}"
        )

    try:

        terminal = mt5.terminal_info()
        account = mt5.account_info()

        if terminal is None:
            raise RuntimeError(
                "MT5 terminal_info unavailable."
            )

        if account is None:
            raise RuntimeError(
                "No MT5 account is logged in."
            )

        if not terminal.connected:
            raise RuntimeError(
                "MT5 terminal is not connected."
            )

        if not mt5.symbol_select(
            SYMBOL,
            True,
        ):
            raise RuntimeError(
                f"Could not select {SYMBOL}: "
                f"{mt5.last_error()}"
            )

        primary_rates = (
            mt5.copy_rates_from_pos(
                SYMBOL,
                mt5.TIMEFRAME_H1,

                # 1 = skip current still-forming candle.
                1,

                PRIMARY_COUNT,
            )
        )

        h4_rates = (
            mt5.copy_rates_from_pos(
                SYMBOL,
                mt5.TIMEFRAME_H4,
                1,
                H4_CONTEXT_COUNT,
            )
        )

        if primary_rates is None:
            raise RuntimeError(
                "Could not read H1 history: "
                f"{mt5.last_error()}"
            )

        if h4_rates is None:
            raise RuntimeError(
                "Could not read H4 history: "
                f"{mt5.last_error()}"
            )

        primary = rates_to_frame(
            primary_rates
        )

        h4 = rates_to_frame(
            h4_rates
        )

        print(
            "Active MT5 account : "
            f"****{str(account.login)[-4:]}"
        )

        print(
            "MT5 server         : "
            f"{account.server}"
        )

        print(
            "H1 candles received: "
            f"{len(primary):,}"
        )

        print(
            "H4 candles received: "
            f"{len(h4):,}"
        )

        if len(primary) < PRIMARY_COUNT:

            raise RuntimeError(
                "MT5 did not provide the required "
                f"{PRIMARY_COUNT:,} H1 candles. "
                f"Received only {len(primary):,}."
            )

        # Exactly 10,000 candles.
        primary = primary.tail(
            PRIMARY_COUNT
        )

        # We need enough earlier H4 history
        # to cover the full H1 test + warmup.
        if len(h4) < 2_600:

            raise RuntimeError(
                "Not enough H4 context candles. "
                f"Received {len(h4):,}; "
                "at least 2,600 are required."
            )

        return primary, h4

    finally:
        mt5.shutdown()


class Strategy6MTFBacktest(
    Strategy
):
    """
    Backtest adapter that mirrors our live architecture:

    H1:
        primary setup / breakout

    H4:
        higher-timeframe direction confirmation

    IMPORTANT:
    No future H4 candle is visible to H1.
    """

    def __init__(
        self,
        h4: pd.DataFrame,
    ) -> None:

        self.base = (
            AdaptiveMultiTimeframeBreakout()
        )

        self.regime_classifier = (
            RegimeClassifier()
        )

        self.name = self.base.name

        self.suitable_regimes = (
            self.base.suitable_regimes
        )

        self.min_bars_required = max(
            self.base.min_bars_required,
            self.regime_classifier.lookback,
        )

        self.h4 = h4.sort_index()

        # MT5 timestamp = BAR OPEN time.
        #
        # Therefore an H4 bar opened at 08:00
        # becomes usable only after 12:00.
        self.h4_close_times = (
            self.h4.index
            + pd.Timedelta(hours=4)
        )


    def generate_signal(
        self,
        df: pd.DataFrame,
        symbol: str,
    ):

        if not self.validate_data(df):
            return None

        # ----------------------------------------
        # Match live regime router behavior.
        # ----------------------------------------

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


        # ----------------------------------------
        # The current H1 candle is considered
        # closed one hour after its MT5 open time.
        # ----------------------------------------

        h1_close_time = (
            pd.Timestamp(df.index[-1])
            + pd.Timedelta(hours=1)
        )


        # ----------------------------------------
        # NO LOOKAHEAD:
        # only H4 candles that were already closed
        # at this historical H1 decision time.
        # ----------------------------------------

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


        return (
            self.base
            .generate_signal_with_context(
                df,
                symbol,
                context_candles={
                    "H4": h4_context,
                },
            )
        )


def main():

    started = time.perf_counter()

    print("")
    print(
        "============================================"
    )
    print(
        " STRATEGY #6 BACKTEST START"
    )
    print(
        "============================================"
    )

    primary, h4 = load_mt5_history()

    print("")
    print(
        "TEST PERIOD"
    )

    print(
        "From :",
        primary.index[0].isoformat(),
    )

    print(
        "To   :",
        primary.index[-1].isoformat(),
    )

    print(
        "Bars :",
        f"{len(primary):,}",
    )


    strategy = Strategy6MTFBacktest(
        h4
    )


    # --------------------------------------------
    # First conservative baseline.
    #
    # NOTE:
    # Existing V1.1 BacktestEngine uses pip-based
    # cost modelling. For GBPUSD this is suitable
    # as a baseline.
    # --------------------------------------------

    config = BacktestConfig(
        initial_balance=3_000.0,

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


    print("")
    print(
        "Running 10,000-candle MTF backtest..."
    )

    result = engine.run(
        primary,
        strategy,
        SYMBOL,
    )


    trades = result["trades"]

    equity = result["equity_curve"]

    report = compute_performance(
        trades,
        equity,
    )


    # ============================================
    # PASS / FAIL GATE
    # ============================================

    passed, failures = (
        report.passes_thresholds(
            min_trades=30,
            min_win_rate=0.0,
            min_profit_factor=1.20,
            max_dd_pct=20.0,
            min_sharpe=0.50,
            min_consistency=0.50,
        )
    )


    if report.expectancy <= 0.0:
        passed = False
        failures.append(
            "expectancy is not positive "
            f"({report.expectancy})"
        )


    if report.total_return_pct <= 0.0:
        passed = False
        failures.append(
            "total return is not positive "
            f"({report.total_return_pct}%)"
        )


    # ============================================
    # Extra diagnostics
    # ============================================

    avg_raw_score = None
    min_raw_score = None
    max_raw_score = None

    sl_count = 0
    tp_count = 0
    end_count = 0


    if len(trades):

        raw_scores = pd.to_numeric(
            trades["ai_confidence"],
            errors="coerce",
        ).dropna()

        if len(raw_scores):
            avg_raw_score = float(
                raw_scores.mean()
            )

            min_raw_score = float(
                raw_scores.min()
            )

            max_raw_score = float(
                raw_scores.max()
            )


        exit_counts = (
            trades["exit_reason"]
            .value_counts()
            .to_dict()
        )

        sl_count = int(
            exit_counts.get(
                "stop_loss",
                0,
            )
        )

        tp_count = int(
            exit_counts.get(
                "take_profit",
                0,
            )
        )

        end_count = int(
            exit_counts.get(
                "end_of_test",
                0,
            )
        )


    elapsed = (
        time.perf_counter()
        - started
    )


    print("")
    print(
        "============================================"
    )
    print(
        " STRATEGY #6 - 10,000 CANDLE RESULTS"
    )
    print(
        "============================================"
    )

    print(
        f"Symbol              : {SYMBOL}"
    )

    print(
        "Primary timeframe   : H1"
    )

    print(
        "Higher timeframe    : H4"
    )

    print(
        f"Candles tested      : {len(primary):,}"
    )

    print(
        f"Trades              : {report.n_trades}"
    )

    print(
        f"Win Rate            : "
        f"{report.win_rate * 100:.2f}%"
    )

    print(
        f"Profit Factor       : "
        f"{report.profit_factor}"
    )

    print(
        f"Expectancy / trade  : "
        f"${report.expectancy:.2f}"
    )

    print(
        f"Average Win         : "
        f"${report.avg_win:.2f}"
    )

    print(
        f"Average Loss        : "
        f"${report.avg_loss:.2f}"
    )

    print(
        f"Average R:R         : "
        f"{report.avg_risk_reward}"
    )

    print(
        f"Max Drawdown        : "
        f"{report.max_drawdown_pct:.2f}%"
    )

    print(
        f"Sharpe Ratio        : "
        f"{report.sharpe_ratio}"
    )

    print(
        f"Sortino Ratio       : "
        f"{report.sortino_ratio}"
    )

    print(
        f"Consistency         : "
        f"{report.consistency_score * 100:.1f}%"
    )

    print(
        f"Total Return        : "
        f"{report.total_return_pct:.2f}%"
    )

    print(
        f"Initial Balance     : "
        f"${config.initial_balance:.2f}"
    )

    print(
        f"Final Balance       : "
        f"${result['final_balance']:.2f}"
    )

    print("")
    print(
        f"TP exits            : {tp_count}"
    )

    print(
        f"SL exits            : {sl_count}"
    )

    print(
        f"End-of-test exits   : {end_count}"
    )

    print("")
    print(
        "Strategy raw score:"
    )

    print(
        f"  Average           : "
        f"{avg_raw_score}"
    )

    print(
        f"  Minimum           : "
        f"{min_raw_score}"
    )

    print(
        f"  Maximum           : "
        f"{max_raw_score}"
    )

    print("")
    print(
        f"Runtime             : "
        f"{elapsed:.1f} seconds"
    )


    # ============================================
    # Save results
    # ============================================

    out_dir = Path(
        "data/backtests"
    )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    stamp = pd.Timestamp.now(
        tz="UTC"
    ).strftime(
        "%Y%m%d-%H%M%S"
    )

    trades_path = (
        out_dir
        / (
            "strategy6_gbpusd_h1_"
            f"10000_{stamp}_trades.csv"
        )
    )

    summary_path = (
        out_dir
        / (
            "strategy6_gbpusd_h1_"
            f"10000_{stamp}_summary.json"
        )
    )


    if len(trades):

        trades.reset_index().to_csv(
            trades_path,
            index=False,
        )


    summary = {
        "strategy": strategy.name,
        "symbol": SYMBOL,
        "primary_timeframe": "H1",
        "context_timeframe": "H4",
        "candles": len(primary),
        "from": (
            primary.index[0].isoformat()
        ),
        "to": (
            primary.index[-1].isoformat()
        ),
        "initial_balance": (
            config.initial_balance
        ),
        "final_balance": float(
            result["final_balance"]
        ),
        "risk_per_trade_pct": (
            config.risk_per_trade_pct
        ),
        "spread_pips": (
            config.spread_pips
        ),
        "slippage_pips": (
            config.slippage_pips
        ),
        "performance": (
            report.to_dict()
        ),
        "avg_raw_score": (
            avg_raw_score
        ),
        "min_raw_score": (
            min_raw_score
        ),
        "max_raw_score": (
            max_raw_score
        ),
        "take_profit_exits": (
            tp_count
        ),
        "stop_loss_exits": (
            sl_count
        ),
        "end_of_test_exits": (
            end_count
        ),
        "pass": bool(passed),
        "failures": failures,
    }


    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )


    print("")
    print(
        "============================================"
    )

    if passed:

        print(
            " STRATEGY #6 10K TEST = PASS ?"
        )

    else:

        print(
            " STRATEGY #6 10K TEST = FAIL ?"
        )

        print("")
        print(
            "Failure reasons:"
        )

        for reason in failures:
            print(
                " -",
                reason,
            )

    print(
        "============================================"
    )

    print("")
    print(
        "Summary saved:"
    )

    print(
        summary_path
    )

    if len(trades):
        print(
            "Trades saved:"
        )

        print(
            trades_path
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
