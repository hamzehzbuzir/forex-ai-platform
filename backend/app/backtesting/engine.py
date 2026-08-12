from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.ai.decision_engine import analyze_market
from app.schemas.ai_analysis import (
    AIAnalysisRequest,
    Candle,
)
from app.schemas.backtesting import (
    BacktestRequest,
    BacktestResponse,
    BacktestTrade,
)
from app.services.mt5_history_service import (
    MT5HistoryBatch,
    read_historical_candles,
)


@dataclass(frozen=True, slots=True)
class SimulatedExit:
    exit_index: int
    exit_price: float
    exit_reason: str
    same_candle_collision: bool


def _simulate_exit(
    *,
    candles: list[Candle],
    entry_index: int,
    direction: str,
    stop_loss: float,
    take_profit: float,
    max_holding_candles: int,
) -> SimulatedExit:
    last_index = min(
        len(candles) - 1,
        entry_index + max_holding_candles - 1,
    )

    for index in range(
        entry_index,
        last_index + 1,
    ):
        candle = candles[index]

        if direction == "BUY":
            stop_hit = candle.low <= stop_loss
            take_hit = candle.high >= take_profit
        else:
            stop_hit = candle.high >= stop_loss
            take_hit = candle.low <= take_profit

        if stop_hit and take_hit:
            # With candle-only data, intrabar order is unknown.
            # The conservative assumption records the stop first.
            return SimulatedExit(
                exit_index=index,
                exit_price=stop_loss,
                exit_reason="STOP_LOSS",
                same_candle_collision=True,
            )

        if stop_hit:
            return SimulatedExit(
                exit_index=index,
                exit_price=stop_loss,
                exit_reason="STOP_LOSS",
                same_candle_collision=False,
            )

        if take_hit:
            return SimulatedExit(
                exit_index=index,
                exit_price=take_profit,
                exit_reason="TAKE_PROFIT",
                same_candle_collision=False,
            )

    return SimulatedExit(
        exit_index=last_index,
        exit_price=candles[last_index].close,
        exit_reason="TIME_EXIT",
        same_candle_collision=False,
    )


def _result_in_r(
    *,
    direction: str,
    entry_price: float,
    exit_price: float,
    stop_distance: float,
) -> float:
    if stop_distance <= 0.0:
        return 0.0

    if direction == "BUY":
        result = (
            exit_price - entry_price
        ) / stop_distance
    else:
        result = (
            entry_price - exit_price
        ) / stop_distance

    return round(result, 4)


def _maximum_drawdown(
    results: list[float],
) -> float:
    equity = 0.0
    peak = 0.0
    maximum_drawdown = 0.0

    for result in results:
        equity += result
        peak = max(peak, equity)
        drawdown = peak - equity
        maximum_drawdown = max(
            maximum_drawdown,
            drawdown,
        )

    return round(maximum_drawdown, 4)


def _maximum_consecutive_losses(
    results: list[float],
) -> int:
    maximum = 0
    current = 0

    for result in results:
        if result < 0.0:
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0

    return maximum


def run_backtest(
    *,
    history: MT5HistoryBatch,
    request: BacktestRequest,
) -> BacktestResponse:
    candles = history.candles

    if len(candles) <= request.warmup_candles:
        raise ValueError(
            "Not enough candles after the warmup period."
        )

    trades: list[BacktestTrade] = []
    signals_evaluated = 0
    qualified_signals = 0

    entry_index = request.warmup_candles

    while entry_index < len(candles):
        window = candles[
            entry_index
            - request.warmup_candles:
            entry_index
        ]

        signals_evaluated += 1

        payload = AIAnalysisRequest(
            symbol=history.symbol,
            timeframe=history.timeframe,
            candles=window,
            minimum_confidence=(
                request.minimum_confidence
            ),
            risk_per_trade=1.0,
        )

        analysis = analyze_market(payload)

        if not (
            analysis.decision in {"BUY", "SELL"}
            and analysis.threshold_passed
        ):
            entry_index += 1
            continue

        qualified_signals += 1

        atr = float(
            analysis.indicators.get(
                "atr_14",
                0.0,
            )
        )

        if atr <= 0.0:
            entry_index += 1
            continue

        entry_candle = candles[entry_index]
        entry_price = entry_candle.open

        stop_distance = (
            atr
            * request.stop_atr_multiplier
        )
        take_distance = (
            stop_distance
            * request.take_profit_rr
        )

        if analysis.decision == "BUY":
            stop_loss = (
                entry_price - stop_distance
            )
            take_profit = (
                entry_price + take_distance
            )
        else:
            stop_loss = (
                entry_price + stop_distance
            )
            take_profit = (
                entry_price - take_distance
            )

        simulated_exit = _simulate_exit(
            candles=candles,
            entry_index=entry_index,
            direction=analysis.decision,
            stop_loss=stop_loss,
            take_profit=take_profit,
            max_holding_candles=(
                request.max_holding_candles
            ),
        )

        result_r = _result_in_r(
            direction=analysis.decision,
            entry_price=entry_price,
            exit_price=(
                simulated_exit.exit_price
            ),
            stop_distance=stop_distance,
        )

        signal_at = window[-1].timestamp
        exit_candle = candles[
            simulated_exit.exit_index
        ]

        trades.append(
            BacktestTrade(
                number=len(trades) + 1,
                direction=analysis.decision,
                confidence=analysis.confidence,
                signal_at=signal_at,
                entry_at=entry_candle.timestamp,
                exit_at=exit_candle.timestamp,
                entry_price=round(
                    entry_price,
                    6,
                ),
                stop_loss=round(
                    stop_loss,
                    6,
                ),
                take_profit=round(
                    take_profit,
                    6,
                ),
                exit_price=round(
                    simulated_exit.exit_price,
                    6,
                ),
                exit_reason=(
                    simulated_exit.exit_reason
                ),
                holding_candles=(
                    simulated_exit.exit_index
                    - entry_index
                    + 1
                ),
                result_r=result_r,
                same_candle_collision=(
                    simulated_exit
                    .same_candle_collision
                ),
            )
        )

        # One trade at a time. Resume after the simulated exit.
        entry_index = (
            simulated_exit.exit_index + 1
        )

    results = [
        trade.result_r
        for trade in trades
    ]

    wins = sum(
        result > 0.0
        for result in results
    )
    losses = sum(
        result < 0.0
        for result in results
    )
    breakeven = len(results) - wins - losses

    gross_profit = sum(
        result
        for result in results
        if result > 0.0
    )
    gross_loss_abs = abs(
        sum(
            result
            for result in results
            if result < 0.0
        )
    )
    net_r = sum(results)

    profit_factor = (
        gross_profit / gross_loss_abs
        if gross_loss_abs > 0.0
        else None
    )

    total_trades = len(trades)
    win_rate = (
        wins / total_trades * 100.0
        if total_trades
        else 0.0
    )
    average_r = (
        net_r / total_trades
        if total_trades
        else 0.0
    )

    maximum_drawdown_r = (
        _maximum_drawdown(results)
    )
    max_consecutive_losses = (
        _maximum_consecutive_losses(
            results
        )
    )

    basic_metrics_passed = (
        total_trades >= 30
        and net_r > 0.0
        and average_r > 0.0
        and profit_factor is not None
        and profit_factor >= 1.20
        and maximum_drawdown_r <= 8.0
    )

    collision_count = sum(
        trade.same_candle_collision
        for trade in trades
    )

    warnings = [
        (
            "Backtest-only mode is active. "
            "No MT5 order was sent."
        ),
        (
            "This V1 backtest uses completed candle OHLC data, "
            "next-candle-open entries, ATR stops, and a fixed "
            "risk/reward target."
        ),
        (
            "Spread, commission, slippage, swaps, news latency, "
            "and broker execution quality are not modeled yet."
        ),
        (
            "A single in-sample historical backtest cannot approve "
            "demo trading. Walk-forward and out-of-sample validation "
            "are still required."
        ),
    ]

    if collision_count:
        warnings.append(
            f"{collision_count} trade(s) touched stop and target "
            "inside the same candle. The conservative assumption "
            "recorded the stop first."
        )

    return BacktestResponse(
        symbol=history.symbol,
        timeframe=history.timeframe,
        data_source="MT5_COMPLETED_HISTORICAL_CANDLES",
        mt5_server=history.server,
        engine_version="AI_RULES_V1",
        first_candle_at=history.first_candle_at,
        last_candle_at=history.last_candle_at,
        candles_loaded=len(candles),
        signals_evaluated=signals_evaluated,
        qualified_signals=qualified_signals,
        total_trades=total_trades,
        wins=wins,
        losses=losses,
        breakeven=breakeven,
        win_rate=round(win_rate, 2),
        average_r=round(average_r, 4),
        net_r=round(net_r, 4),
        gross_profit_r=round(
            gross_profit,
            4,
        ),
        gross_loss_r=round(
            gross_loss_abs,
            4,
        ),
        profit_factor=(
            round(profit_factor, 4)
            if profit_factor is not None
            else None
        ),
        maximum_drawdown_r=(
            maximum_drawdown_r
        ),
        maximum_consecutive_losses=(
            max_consecutive_losses
        ),
        minimum_confidence=(
            request.minimum_confidence
        ),
        stop_atr_multiplier=(
            request.stop_atr_multiplier
        ),
        take_profit_rr=(
            request.take_profit_rr
        ),
        max_holding_candles=(
            request.max_holding_candles
        ),
        basic_metrics_passed=(
            basic_metrics_passed
        ),
        approved_for_demo=False,
        mode="BACKTEST_ONLY",
        generated_at=datetime.now(
            timezone.utc
        ),
        trades=trades,
        warnings=warnings,
    )


def run_mt5_backtest(
    request: BacktestRequest,
) -> BacktestResponse:
    history = read_historical_candles(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
    )

    return run_backtest(
        history=history,
        request=request,
    )
