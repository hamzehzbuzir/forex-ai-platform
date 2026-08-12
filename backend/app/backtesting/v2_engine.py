from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import product
from math import ceil

from app.ai.decision_engine import analyze_market
from app.schemas.ai_analysis import AIAnalysisRequest, Candle
from app.schemas.backtesting_v2 import (
    BacktestParameters,
    BacktestV2Metrics,
    BacktestV2Request,
    BacktestV2Response,
    BacktestV2Trade,
    OptimizationCandidate,
    OptimizationRequest,
    OptimizationResponse,
    SessionFilter,
    WalkForwardFold,
    WalkForwardRequest,
    WalkForwardResponse,
)
from app.services.mt5_history_service import (
    MT5HistoryBatch,
    read_historical_candles,
)


_ENGINE_VERSION = "AI_RULES_V2_COST_AWARE"
_FALLBACK_SPREAD_POINTS = 20.0


@dataclass(frozen=True, slots=True)
class SimulatedExitV2:
    exit_index: int
    raw_exit_price: float
    exit_price: float
    exit_reason: str
    same_candle_collision: bool


@dataclass(frozen=True, slots=True)
class BacktestRunV2:
    response: BacktestV2Response
    net_results: list[float]


def _session_allows(
    timestamp: datetime,
    session_filter: SessionFilter,
) -> bool:
    if session_filter == "ALL":
        return True

    hour = timestamp.astimezone(timezone.utc).hour

    if session_filter == "ASIA":
        return 0 <= hour < 9
    if session_filter == "LONDON":
        return 7 <= hour < 16
    if session_filter == "NEW_YORK":
        return 13 <= hour < 22
    if session_filter == "LONDON_NEW_YORK":
        return 7 <= hour < 22

    return False


def _effective_spread_points(
    history: MT5HistoryBatch,
    requested_spread_points: float | None,
) -> tuple[float, bool]:
    if requested_spread_points is not None:
        return float(requested_spread_points), False

    if history.current_spread_points > 0.0:
        return float(history.current_spread_points), False

    return _FALLBACK_SPREAD_POINTS, True


def _simulate_exit(
    *,
    candles: list[Candle],
    entry_index: int,
    evaluation_end: int,
    direction: str,
    stop_loss: float,
    take_profit: float,
    spread_price: float,
    slippage_price: float,
    max_holding_candles: int,
) -> SimulatedExitV2:
    last_index = min(
        evaluation_end - 1,
        entry_index + max_holding_candles - 1,
    )

    for index in range(entry_index, last_index + 1):
        candle = candles[index]

        if direction == "BUY":
            stop_hit = candle.low <= stop_loss
            take_hit = candle.high >= take_profit
            stop_raw_exit = stop_loss
            take_raw_exit = take_profit
        else:
            # MT5 candle OHLC is treated as bid. A SELL closes at ask,
            # therefore the spread is added to the candle for triggers.
            ask_high = candle.high + spread_price
            ask_low = candle.low + spread_price
            stop_hit = ask_high >= stop_loss
            take_hit = ask_low <= take_profit
            stop_raw_exit = stop_loss - spread_price
            take_raw_exit = take_profit - spread_price

        if stop_hit and take_hit:
            raw_exit = stop_raw_exit
            actual_exit = (
                raw_exit - slippage_price
                if direction == "BUY"
                else raw_exit + spread_price + slippage_price
            )
            return SimulatedExitV2(
                exit_index=index,
                raw_exit_price=raw_exit,
                exit_price=actual_exit,
                exit_reason="STOP_LOSS",
                same_candle_collision=True,
            )

        if stop_hit:
            raw_exit = stop_raw_exit
            actual_exit = (
                raw_exit - slippage_price
                if direction == "BUY"
                else raw_exit + spread_price + slippage_price
            )
            return SimulatedExitV2(
                exit_index=index,
                raw_exit_price=raw_exit,
                exit_price=actual_exit,
                exit_reason="STOP_LOSS",
                same_candle_collision=False,
            )

        if take_hit:
            raw_exit = take_raw_exit
            actual_exit = (
                raw_exit - slippage_price
                if direction == "BUY"
                else raw_exit + spread_price + slippage_price
            )
            return SimulatedExitV2(
                exit_index=index,
                raw_exit_price=raw_exit,
                exit_price=actual_exit,
                exit_reason="TAKE_PROFIT",
                same_candle_collision=False,
            )

    raw_exit = candles[last_index].close
    actual_exit = (
        raw_exit - slippage_price
        if direction == "BUY"
        else raw_exit + spread_price + slippage_price
    )
    return SimulatedExitV2(
        exit_index=last_index,
        raw_exit_price=raw_exit,
        exit_price=actual_exit,
        exit_reason="TIME_EXIT",
        same_candle_collision=False,
    )


def _directional_result_r(
    *,
    direction: str,
    entry_price: float,
    exit_price: float,
    stop_distance: float,
) -> float:
    if stop_distance <= 0.0:
        return 0.0

    if direction == "BUY":
        return (exit_price - entry_price) / stop_distance
    return (entry_price - exit_price) / stop_distance


def _maximum_drawdown(results: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    maximum_drawdown = 0.0

    for result in results:
        equity += result
        peak = max(peak, equity)
        maximum_drawdown = max(maximum_drawdown, peak - equity)

    return round(maximum_drawdown, 4)


def _maximum_consecutive_losses(results: list[float]) -> int:
    maximum = 0
    current = 0

    for result in results:
        if result < 0.0:
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0

    return maximum


def _build_metrics(
    *,
    net_results: list[float],
    gross_results: list[float],
    costs: list[float],
) -> BacktestV2Metrics:
    total_trades = len(net_results)
    wins = sum(result > 0.0 for result in net_results)
    losses = sum(result < 0.0 for result in net_results)
    breakeven = total_trades - wins - losses

    gross_profit = sum(result for result in net_results if result > 0.0)
    gross_loss_abs = abs(sum(result for result in net_results if result < 0.0))
    gross_net_r = sum(gross_results)
    total_cost_r = sum(costs)
    net_r = sum(net_results)

    profit_factor = (
        gross_profit / gross_loss_abs
        if gross_loss_abs > 0.0
        else None
    )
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
    maximum_drawdown_r = _maximum_drawdown(net_results)
    maximum_consecutive_losses = _maximum_consecutive_losses(net_results)

    basic_metrics_passed = (
        total_trades >= 30
        and net_r > 0.0
        and average_r > 0.0
        and profit_factor is not None
        and profit_factor >= 1.20
        and maximum_drawdown_r <= 8.0
        and maximum_consecutive_losses <= 7
    )

    return BacktestV2Metrics(
        total_trades=total_trades,
        wins=wins,
        losses=losses,
        breakeven=breakeven,
        win_rate=round(win_rate, 2),
        average_r=round(average_r, 4),
        gross_net_r=round(gross_net_r, 4),
        total_cost_r=round(total_cost_r, 4),
        net_r=round(net_r, 4),
        gross_profit_r=round(gross_profit, 4),
        gross_loss_r=round(gross_loss_abs, 4),
        profit_factor=(
            round(profit_factor, 4)
            if profit_factor is not None
            else None
        ),
        maximum_drawdown_r=maximum_drawdown_r,
        maximum_consecutive_losses=maximum_consecutive_losses,
        basic_metrics_passed=basic_metrics_passed,
    )


def _run_backtest_v2(
    *,
    history: MT5HistoryBatch,
    request: BacktestV2Request,
    evaluation_start: int | None = None,
    evaluation_end: int | None = None,
    include_trades: bool = True,
) -> BacktestRunV2:
    candles = history.candles

    start = max(
        request.warmup_candles,
        evaluation_start if evaluation_start is not None else request.warmup_candles,
    )
    end = min(
        len(candles),
        evaluation_end if evaluation_end is not None else len(candles),
    )

    if end - start < 1:
        raise ValueError("The selected evaluation range contains no tradable candles.")

    effective_spread_points, used_fallback_spread = _effective_spread_points(
        history,
        request.spread_points,
    )
    spread_price = effective_spread_points * history.point
    slippage_price = request.slippage_points * history.point

    trades: list[BacktestV2Trade] = []
    signals_evaluated = 0
    qualified_signals = 0
    filtered_by_session = 0
    filtered_by_volatility = 0

    gross_results: list[float] = []
    net_results: list[float] = []
    costs: list[float] = []

    entry_index = start

    while entry_index < end:
        window = candles[
            entry_index - request.warmup_candles:
            entry_index
        ]
        if len(window) < request.warmup_candles:
            entry_index += 1
            continue

        signals_evaluated += 1

        payload = AIAnalysisRequest(
            symbol=history.symbol,
            timeframe=history.timeframe,
            candles=window,
            minimum_confidence=request.minimum_confidence,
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
        entry_candle = candles[entry_index]

        if not _session_allows(entry_candle.timestamp, request.session_filter):
            filtered_by_session += 1
            entry_index += 1
            continue

        atr = float(analysis.indicators.get("atr_14", 0.0))
        if atr <= 0.0 or entry_candle.open <= 0.0:
            entry_index += 1
            continue

        atr_percent = atr / entry_candle.open * 100.0
        if not (
            request.minimum_atr_percent
            <= atr_percent
            <= request.maximum_atr_percent
        ):
            filtered_by_volatility += 1
            entry_index += 1
            continue

        raw_entry_price = entry_candle.open
        actual_entry_price = (
            raw_entry_price + spread_price + slippage_price
            if analysis.decision == "BUY"
            else raw_entry_price - slippage_price
        )

        stop_distance = atr * request.stop_atr_multiplier
        if stop_distance <= 0.0:
            entry_index += 1
            continue

        take_distance = stop_distance * request.take_profit_rr

        if analysis.decision == "BUY":
            stop_loss = actual_entry_price - stop_distance
            take_profit = actual_entry_price + take_distance
        else:
            stop_loss = actual_entry_price + stop_distance
            take_profit = actual_entry_price - take_distance

        simulated_exit = _simulate_exit(
            candles=candles,
            entry_index=entry_index,
            evaluation_end=end,
            direction=analysis.decision,
            stop_loss=stop_loss,
            take_profit=take_profit,
            spread_price=spread_price,
            slippage_price=slippage_price,
            max_holding_candles=request.max_holding_candles,
        )

        holding_candles = simulated_exit.exit_index - entry_index + 1

        gross_result_r = _directional_result_r(
            direction=analysis.decision,
            entry_price=raw_entry_price,
            exit_price=simulated_exit.raw_exit_price,
            stop_distance=stop_distance,
        )
        execution_result_r = _directional_result_r(
            direction=analysis.decision,
            entry_price=actual_entry_price,
            exit_price=simulated_exit.exit_price,
            stop_distance=stop_distance,
        )
        execution_cost_r = max(0.0, gross_result_r - execution_result_r)
        swap_r = request.swap_r_per_candle * holding_candles
        total_cost_r = execution_cost_r + request.commission_r + swap_r
        net_result_r = gross_result_r - total_cost_r

        gross_result_r = round(gross_result_r, 4)
        execution_cost_r = round(execution_cost_r, 4)
        swap_r = round(swap_r, 4)
        total_cost_r = round(total_cost_r, 4)
        net_result_r = round(net_result_r, 4)

        gross_results.append(gross_result_r)
        costs.append(total_cost_r)
        net_results.append(net_result_r)

        exit_candle = candles[simulated_exit.exit_index]
        trade = BacktestV2Trade(
            number=len(net_results),
            direction=analysis.decision,
            confidence=round(float(analysis.confidence), 2),
            signal_at=window[-1].timestamp,
            entry_at=entry_candle.timestamp,
            exit_at=exit_candle.timestamp,
            raw_entry_price=round(raw_entry_price, history.digits),
            entry_price=round(actual_entry_price, history.digits),
            stop_loss=round(stop_loss, history.digits),
            take_profit=round(take_profit, history.digits),
            raw_exit_price=round(simulated_exit.raw_exit_price, history.digits),
            exit_price=round(simulated_exit.exit_price, history.digits),
            exit_reason=simulated_exit.exit_reason,
            holding_candles=holding_candles,
            atr_percent=round(atr_percent, 4),
            gross_result_r=gross_result_r,
            execution_cost_r=execution_cost_r,
            commission_r=round(request.commission_r, 4),
            swap_r=swap_r,
            total_cost_r=total_cost_r,
            net_result_r=net_result_r,
            same_candle_collision=simulated_exit.same_candle_collision,
        )
        if include_trades:
            trades.append(trade)

        # Only one open position is allowed in this simulation.
        entry_index = simulated_exit.exit_index + 1

    metrics = _build_metrics(
        net_results=net_results,
        gross_results=gross_results,
        costs=costs,
    )

    collision_count = sum(
        trade.same_candle_collision
        for trade in trades
    )

    warnings = [
        "Backtest-only mode is active. No MT5 order was sent.",
        (
            "V2 includes spread, slippage, commission, optional swap, "
            "session filtering, and ATR-percent volatility filtering."
        ),
        (
            "MT5 does not provide historical spread in this candle feed. "
            "The configured spread or current broker spread snapshot is "
            "applied uniformly to historical candles."
        ),
        (
            "Candle-only data cannot reproduce tick order inside a candle. "
            "When stop and target are both touched, the stop is recorded first."
        ),
        (
            "A positive backtest does not predict future profit. Demo execution "
            "still requires walk-forward validation and manual safety review."
        ),
    ]

    if used_fallback_spread:
        warnings.append(
            f"MT5 reported zero current spread, so fallback spread "
            f"{_FALLBACK_SPREAD_POINTS} points was used."
        )
    if collision_count:
        warnings.append(
            f"{collision_count} trade(s) touched stop and target in the same candle."
        )

    response = BacktestV2Response(
        symbol=history.symbol,
        timeframe=history.timeframe,
        data_source="MT5_COMPLETED_HISTORICAL_CANDLES",
        mt5_server=history.server,
        engine_version=_ENGINE_VERSION,
        first_candle_at=candles[start].timestamp,
        last_candle_at=candles[end - 1].timestamp,
        candles_loaded=len(candles),
        signals_evaluated=signals_evaluated,
        qualified_signals=qualified_signals,
        filtered_by_session=filtered_by_session,
        filtered_by_volatility=filtered_by_volatility,
        point_size=history.point,
        digits=history.digits,
        broker_spread_snapshot_points=history.current_spread_points,
        effective_spread_points=effective_spread_points,
        slippage_points=request.slippage_points,
        commission_r=request.commission_r,
        swap_r_per_candle=request.swap_r_per_candle,
        minimum_confidence=request.minimum_confidence,
        stop_atr_multiplier=request.stop_atr_multiplier,
        take_profit_rr=request.take_profit_rr,
        max_holding_candles=request.max_holding_candles,
        session_filter=request.session_filter,
        minimum_atr_percent=request.minimum_atr_percent,
        maximum_atr_percent=request.maximum_atr_percent,
        metrics=metrics,
        approved_for_demo=False,
        mode="BACKTEST_ONLY",
        generated_at=datetime.now(timezone.utc),
        trades=trades,
        warnings=warnings,
    )

    return BacktestRunV2(response=response, net_results=net_results)


def run_mt5_backtest_v2(request: BacktestV2Request) -> BacktestV2Response:
    history = read_historical_candles(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
    )
    return _run_backtest_v2(
        history=history,
        request=request,
    ).response


def _candidate_score(
    metrics: BacktestV2Metrics,
    minimum_trades: int,
) -> float:
    profit_factor = metrics.profit_factor or 0.0
    score = (
        metrics.net_r
        + metrics.average_r * 25.0
        + min(profit_factor, 3.0) * 3.0
        - metrics.maximum_drawdown_r * 1.25
        - metrics.maximum_consecutive_losses * 0.20
    )

    if metrics.total_trades < minimum_trades:
        score -= 1000.0 + (minimum_trades - metrics.total_trades) * 10.0
    if metrics.net_r <= 0.0:
        score -= 100.0
    if metrics.basic_metrics_passed:
        score += 5.0

    return round(score, 4)


def _parameter_grid(request: OptimizationRequest) -> list[BacktestParameters]:
    return [
        BacktestParameters(
            minimum_confidence=confidence,
            stop_atr_multiplier=stop_atr,
            take_profit_rr=take_profit_rr,
            max_holding_candles=max_holding,
            session_filter=session,
        )
        for confidence, stop_atr, take_profit_rr, max_holding, session in product(
            request.confidence_values,
            request.stop_atr_values,
            request.take_profit_rr_values,
            request.max_holding_values,
            request.session_values,
        )
    ]


def _request_from_parameters(
    request: OptimizationRequest,
    parameters: BacktestParameters,
) -> BacktestV2Request:
    return BacktestV2Request(
        symbol=request.symbol,
        timeframe=request.timeframe,
        candle_count=request.candle_count,
        minimum_confidence=parameters.minimum_confidence,
        warmup_candles=request.warmup_candles,
        stop_atr_multiplier=parameters.stop_atr_multiplier,
        take_profit_rr=parameters.take_profit_rr,
        max_holding_candles=parameters.max_holding_candles,
        spread_points=request.spread_points,
        slippage_points=request.slippage_points,
        commission_r=request.commission_r,
        swap_r_per_candle=request.swap_r_per_candle,
        session_filter=parameters.session_filter,
        minimum_atr_percent=request.minimum_atr_percent,
        maximum_atr_percent=request.maximum_atr_percent,
    )


def _optimize_history(
    *,
    history: MT5HistoryBatch,
    request: OptimizationRequest,
    evaluation_start: int | None = None,
    evaluation_end: int | None = None,
) -> list[OptimizationCandidate]:
    candidates: list[OptimizationCandidate] = []

    for parameters in _parameter_grid(request):
        backtest_request = _request_from_parameters(request, parameters)
        run = _run_backtest_v2(
            history=history,
            request=backtest_request,
            evaluation_start=evaluation_start,
            evaluation_end=evaluation_end,
            include_trades=False,
        )
        metrics = run.response.metrics
        candidates.append(
            OptimizationCandidate(
                rank=0,
                parameters=parameters,
                score=_candidate_score(metrics, request.minimum_trades),
                minimum_trades_passed=(
                    metrics.total_trades >= request.minimum_trades
                ),
                metrics=metrics,
            )
        )

    candidates.sort(
        key=lambda candidate: (
            candidate.score,
            candidate.metrics.net_r,
            candidate.metrics.profit_factor or 0.0,
            -candidate.metrics.maximum_drawdown_r,
        ),
        reverse=True,
    )

    return [
        candidate.model_copy(update={"rank": index})
        for index, candidate in enumerate(candidates, start=1)
    ]


def run_mt5_optimization(request: OptimizationRequest) -> OptimizationResponse:
    history = read_historical_candles(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
    )
    ranked = _optimize_history(history=history, request=request)
    effective_spread_points, _ = _effective_spread_points(
        history,
        request.spread_points,
    )

    return OptimizationResponse(
        symbol=history.symbol,
        timeframe=history.timeframe,
        candles_loaded=len(history.candles),
        combinations_tested=len(ranked),
        point_size=history.point,
        broker_spread_snapshot_points=history.current_spread_points,
        effective_spread_points=effective_spread_points,
        best_candidate=ranked[0] if ranked else None,
        candidates=ranked[: request.top_n],
        generated_at=datetime.now(timezone.utc),
        approved_for_demo=False,
        mode="BACKTEST_OPTIMIZATION_ONLY",
        warnings=[
            "Optimization is performed on historical data and can overfit.",
            "Do not select parameters from optimization alone.",
            "Use the walk-forward endpoint to test each selected parameter set out of sample.",
            "No MT5 order was sent.",
        ],
    )


def _aggregate_fold_metrics(
    runs: list[BacktestRunV2],
) -> BacktestV2Metrics:
    net_results: list[float] = []
    gross_results: list[float] = []
    costs: list[float] = []

    for run in runs:
        net_results.extend(run.net_results)
        for trade in run.response.trades:
            gross_results.append(trade.gross_result_r)
            costs.append(trade.total_cost_r)

    return _build_metrics(
        net_results=net_results,
        gross_results=gross_results,
        costs=costs,
    )


def run_mt5_walk_forward(request: WalkForwardRequest) -> WalkForwardResponse:
    history = read_historical_candles(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
    )
    candles = history.candles

    initial_train_end = max(
        request.warmup_candles + 300,
        int(len(candles) * request.initial_training_fraction),
    )
    remaining = len(candles) - initial_train_end
    test_size = remaining // request.folds

    if test_size < request.minimum_test_candles:
        raise ValueError(
            "Not enough candles for the requested walk-forward folds. "
            f"Each fold would have {test_size} test candles, but "
            f"minimum_test_candles={request.minimum_test_candles}. "
            "Increase candle_count, reduce folds, or reduce the minimum."
        )

    fold_results: list[WalkForwardFold] = []
    test_runs: list[BacktestRunV2] = []

    for fold_index in range(request.folds):
        training_end = initial_train_end + fold_index * test_size
        testing_start = training_end
        testing_end = (
            len(candles)
            if fold_index == request.folds - 1
            else min(len(candles), testing_start + test_size)
        )

        ranked = _optimize_history(
            history=history,
            request=request,
            evaluation_start=request.warmup_candles,
            evaluation_end=training_end,
        )
        if not ranked:
            raise ValueError(f"No optimization candidate was produced for fold {fold_index + 1}.")

        best = ranked[0]
        fold_backtest_request = _request_from_parameters(
            request,
            best.parameters,
        )
        test_run = _run_backtest_v2(
            history=history,
            request=fold_backtest_request,
            evaluation_start=testing_start,
            evaluation_end=testing_end,
            include_trades=True,
        )
        test_runs.append(test_run)

        test_metrics = test_run.response.metrics
        testing_passed = (
            test_metrics.total_trades >= 5
            and test_metrics.net_r > 0.0
            and test_metrics.average_r > 0.0
            and (test_metrics.profit_factor or 0.0) >= 1.0
            and test_metrics.maximum_drawdown_r <= 4.0
        )

        fold_results.append(
            WalkForwardFold(
                fold=fold_index + 1,
                training_first_candle_at=candles[0].timestamp,
                training_last_candle_at=candles[training_end - 1].timestamp,
                testing_first_candle_at=candles[testing_start].timestamp,
                testing_last_candle_at=candles[testing_end - 1].timestamp,
                training_candles=training_end,
                testing_candles=testing_end - testing_start,
                best_parameters=best.parameters,
                training_score=best.score,
                training_metrics=best.metrics,
                testing_metrics=test_metrics,
                testing_passed=testing_passed,
            )
        )

    aggregate_metrics = _aggregate_fold_metrics(test_runs)
    profitable_folds = sum(
        fold.testing_metrics.net_r > 0.0
        for fold in fold_results
    )
    stability_rate = (
        profitable_folds / len(fold_results) * 100.0
        if fold_results
        else 0.0
    )
    required_profitable_folds = ceil(len(fold_results) * 2.0 / 3.0)
    worst_fold_net_r = min(
        (fold.testing_metrics.net_r for fold in fold_results),
        default=0.0,
    )

    walk_forward_passed = (
        aggregate_metrics.total_trades >= 30
        and aggregate_metrics.net_r > 0.0
        and aggregate_metrics.average_r > 0.0
        and (aggregate_metrics.profit_factor or 0.0) >= 1.20
        and aggregate_metrics.maximum_drawdown_r <= 8.0
        and profitable_folds >= required_profitable_folds
        and worst_fold_net_r >= -4.0
    )

    return WalkForwardResponse(
        symbol=history.symbol,
        timeframe=history.timeframe,
        candles_loaded=len(candles),
        folds_requested=request.folds,
        folds_completed=len(fold_results),
        profitable_folds=profitable_folds,
        stability_rate=round(stability_rate, 2),
        aggregate_test_metrics=aggregate_metrics,
        fold_results=fold_results,
        walk_forward_passed=walk_forward_passed,
        eligible_for_demo_review=walk_forward_passed,
        approved_for_demo=False,
        mode="WALK_FORWARD_BACKTEST_ONLY",
        generated_at=datetime.now(timezone.utc),
        warnings=[
            "All fold test periods are out of sample relative to their optimization period.",
            "The training window expands forward; no future candle is used to choose prior fold parameters.",
            "Uniform historical spread and candle-only execution remain approximations.",
            "Passing this gate only makes the strategy eligible for manual demo review; it does not authorize trading.",
            "No MT5 order was sent.",
        ],
    )
