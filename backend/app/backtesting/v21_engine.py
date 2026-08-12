from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from app.ai.decision_engine_v21 import ENGINE_VERSION, StrategySignalV21, analyze_market_v21
from app.ai.feature_engine_v2 import resample_candles, timeframe_context_targets
from app.schemas.ai_analysis import AIAnalysisRequest, Candle
from app.schemas.strategy_v21 import (
    DiagnosticRowV21,
    StrategyV21BacktestRequest,
    StrategyV21BacktestResponse,
    StrategyV21Metrics,
    StrategyV21Trade,
)
from app.services.mt5_history_service import MT5HistoryBatch, read_historical_candles

_FALLBACK_SPREAD_POINTS = 20.0


@dataclass(frozen=True, slots=True)
class SimulatedExitV21:
    exit_index: int
    raw_exit_price: float
    exit_price: float
    exit_reason: str
    same_candle_collision: bool


def _effective_spread_points(
    history: MT5HistoryBatch,
    requested: float | None,
) -> tuple[float, bool]:
    if requested is not None:
        return float(requested), False
    if history.current_spread_points > 0.0:
        return float(history.current_spread_points), False
    return _FALLBACK_SPREAD_POINTS, True


def _simulate_exit(
    *,
    candles: list[Candle],
    entry_index: int,
    end: int,
    direction: str,
    stop_loss: float,
    take_profit: float,
    spread_price: float,
    slippage_price: float,
    max_holding_candles: int,
) -> SimulatedExitV21:
    last_index = min(end - 1, entry_index + max_holding_candles - 1)

    for index in range(entry_index, last_index + 1):
        candle = candles[index]
        if direction == "BUY":
            stop_hit = candle.low <= stop_loss
            take_hit = candle.high >= take_profit
            stop_raw = stop_loss
            take_raw = take_profit
        else:
            ask_high = candle.high + spread_price
            ask_low = candle.low + spread_price
            stop_hit = ask_high >= stop_loss
            take_hit = ask_low <= take_profit
            stop_raw = stop_loss - spread_price
            take_raw = take_profit - spread_price

        if stop_hit and take_hit:
            raw_exit = stop_raw
            actual_exit = (
                raw_exit - slippage_price
                if direction == "BUY"
                else raw_exit + spread_price + slippage_price
            )
            return SimulatedExitV21(index, raw_exit, actual_exit, "STOP_LOSS", True)

        if stop_hit:
            raw_exit = stop_raw
            actual_exit = (
                raw_exit - slippage_price
                if direction == "BUY"
                else raw_exit + spread_price + slippage_price
            )
            return SimulatedExitV21(index, raw_exit, actual_exit, "STOP_LOSS", False)

        if take_hit:
            raw_exit = take_raw
            actual_exit = (
                raw_exit - slippage_price
                if direction == "BUY"
                else raw_exit + spread_price + slippage_price
            )
            return SimulatedExitV21(index, raw_exit, actual_exit, "TAKE_PROFIT", False)

    raw_exit = candles[last_index].close
    actual_exit = (
        raw_exit - slippage_price
        if direction == "BUY"
        else raw_exit + spread_price + slippage_price
    )
    return SimulatedExitV21(last_index, raw_exit, actual_exit, "TIME_EXIT", False)


def _result_r(direction: str, entry: float, exit_price: float, stop_distance: float) -> float:
    if stop_distance <= 0.0:
        return 0.0
    if direction == "BUY":
        return (exit_price - entry) / stop_distance
    return (entry - exit_price) / stop_distance


def _maximum_drawdown(results: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    maximum = 0.0
    for result in results:
        equity += result
        peak = max(peak, equity)
        maximum = max(maximum, peak - equity)
    return round(maximum, 4)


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


def _metrics(trades: list[StrategyV21Trade]) -> StrategyV21Metrics:
    net = [trade.net_result_r for trade in trades]
    gross = [trade.gross_result_r for trade in trades]
    costs = [trade.total_cost_r for trade in trades]
    wins = sum(value > 0.0 for value in net)
    losses = sum(value < 0.0 for value in net)
    breakeven = len(net) - wins - losses
    profit = sum(value for value in net if value > 0.0)
    loss = abs(sum(value for value in net if value < 0.0))
    profit_factor = profit / loss if loss > 0.0 else None
    net_r = sum(net)
    average_r = net_r / len(net) if net else 0.0
    drawdown = _maximum_drawdown(net)
    consecutive = _maximum_consecutive_losses(net)

    passed = (
        len(net) >= 150
        and net_r > 0.0
        and average_r >= 0.08
        and profit_factor is not None
        and profit_factor >= 1.30
        and drawdown <= 8.0
        and consecutive <= 5
    )

    return StrategyV21Metrics(
        total_trades=len(net),
        wins=wins,
        losses=losses,
        breakeven=breakeven,
        win_rate=round(wins / len(net) * 100.0, 2) if net else 0.0,
        average_r=round(average_r, 4),
        gross_net_r=round(sum(gross), 4),
        total_cost_r=round(sum(costs), 4),
        net_r=round(net_r, 4),
        gross_profit_r=round(profit, 4),
        gross_loss_r=round(loss, 4),
        profit_factor=round(profit_factor, 4) if profit_factor is not None else None,
        maximum_drawdown_r=drawdown,
        maximum_consecutive_losses=consecutive,
        basic_metrics_passed=passed,
    )


def _diagnostics(trades: list[StrategyV21Trade], attribute: str) -> list[DiagnosticRowV21]:
    groups: dict[str, list[StrategyV21Trade]] = defaultdict(list)
    for trade in trades:
        groups[str(getattr(trade, attribute))].append(trade)

    rows: list[DiagnosticRowV21] = []
    for key, group in sorted(groups.items()):
        results = [trade.net_result_r for trade in group]
        wins = sum(value > 0.0 for value in results)
        losses = sum(value < 0.0 for value in results)
        profit = sum(value for value in results if value > 0.0)
        loss = abs(sum(value for value in results if value < 0.0))
        pf = profit / loss if loss > 0.0 else None
        rows.append(
            DiagnosticRowV21(
                key=key,
                trades=len(group),
                wins=wins,
                losses=losses,
                win_rate=round(wins / len(group) * 100.0, 2) if group else 0.0,
                net_r=round(sum(results), 4),
                profit_factor=round(pf, 4) if pf is not None else None,
            )
        )
    return rows


def _historical_context(window: list[Candle], timeframe: str) -> dict[str, list[Candle]]:
    return {
        target: resample_candles(window, target)
        for target in timeframe_context_targets(timeframe)
    }


def _stop_and_target(
    *,
    signal: StrategySignalV21,
    direction: str,
    actual_entry: float,
    request: StrategyV21BacktestRequest,
) -> tuple[float, float, float]:
    atr = signal.atr
    if atr <= 0.0:
        raise ValueError("ATR must be positive.")

    floor = max(request.stop_atr_floor, signal.recommended_stop_atr_floor)
    ceiling = min(request.stop_atr_ceiling, signal.recommended_stop_atr_ceiling)
    if floor >= ceiling:
        ceiling = floor + 0.25

    if direction == "BUY":
        floor_stop = actual_entry - atr * floor
        swing_stop = signal.recent_swing_low - atr * request.swing_buffer_atr
        candidate = min(floor_stop, swing_stop)
        maximum_stop = actual_entry - atr * ceiling
        stop_loss = max(candidate, maximum_stop)
        distance = actual_entry - stop_loss
        take_profit = actual_entry + distance * request.take_profit_rr
    else:
        floor_stop = actual_entry + atr * floor
        swing_stop = signal.recent_swing_high + atr * request.swing_buffer_atr
        candidate = max(floor_stop, swing_stop)
        maximum_stop = actual_entry + atr * ceiling
        stop_loss = min(candidate, maximum_stop)
        distance = stop_loss - actual_entry
        take_profit = actual_entry - distance * request.take_profit_rr

    return stop_loss, take_profit, distance


def run_mt5_backtest_v21(
    request: StrategyV21BacktestRequest,
) -> StrategyV21BacktestResponse:
    history = read_historical_candles(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
    )
    candles = history.candles
    start = request.warmup_candles
    end = len(candles)

    spread_points, used_fallback = _effective_spread_points(history, request.spread_points)
    spread_price = spread_points * history.point
    slippage_price = request.slippage_points * history.point

    trades: list[StrategyV21Trade] = []
    rejection_counts: Counter[str] = Counter()
    regime_counts: Counter[str] = Counter()
    setup_counts: Counter[str] = Counter()
    signals_evaluated = 0
    qualified_signals = 0
    consecutive_losses = 0

    index = start
    while index < end:
        window = candles[index - request.warmup_candles:index]
        if len(window) < request.warmup_candles:
            index += 1
            continue

        payload = AIAnalysisRequest(
            symbol=history.symbol,
            timeframe=history.timeframe,
            candles=window,
            context_candles=_historical_context(window, history.timeframe),
            point_size=history.point,
            spread_points=spread_points,
            minimum_confidence=request.minimum_confidence,
            session_filter=request.session_filter,
            risk_per_trade=1.0,
            enable_regime_filter=True,
        )
        signal = analyze_market_v21(payload)
        signals_evaluated += 1
        regime_counts[signal.market_regime] += 1
        setup_counts[signal.entry_setup] += 1

        if not signal.threshold_passed or signal.decision not in {"BUY", "SELL"}:
            rejection_counts.update(signal.rejection_codes or ["UNQUALIFIED"])
            index += 1
            continue

        qualified_signals += 1
        entry_candle = candles[index]
        raw_entry = entry_candle.open
        actual_entry = (
            raw_entry + spread_price + slippage_price
            if signal.decision == "BUY"
            else raw_entry - slippage_price
        )

        stop_loss, take_profit, stop_distance = _stop_and_target(
            signal=signal,
            direction=signal.decision,
            actual_entry=actual_entry,
            request=request,
        )
        if stop_distance <= 0.0:
            rejection_counts["INVALID_STOP_DISTANCE"] += 1
            index += 1
            continue

        simulated = _simulate_exit(
            candles=candles,
            entry_index=index,
            end=end,
            direction=signal.decision,
            stop_loss=stop_loss,
            take_profit=take_profit,
            spread_price=spread_price,
            slippage_price=slippage_price,
            max_holding_candles=request.max_holding_candles,
        )
        holding = simulated.exit_index - index + 1
        gross_r = _result_r(
            signal.decision,
            raw_entry,
            simulated.raw_exit_price,
            stop_distance,
        )
        execution_r = _result_r(
            signal.decision,
            actual_entry,
            simulated.exit_price,
            stop_distance,
        )
        execution_cost = max(0.0, gross_r - execution_r)
        swap_r = request.swap_r_per_candle * holding
        total_cost = execution_cost + request.commission_r + swap_r
        net_r = gross_r - total_cost

        trade = StrategyV21Trade(
            number=len(trades) + 1,
            direction=signal.decision,
            entry_setup=signal.entry_setup,
            market_regime=signal.market_regime,
            confidence=round(signal.confidence, 2),
            higher_timeframe_alignment=round(signal.higher_timeframe_alignment, 4),
            signal_at=window[-1].timestamp,
            entry_at=entry_candle.timestamp,
            exit_at=candles[simulated.exit_index].timestamp,
            raw_entry_price=round(raw_entry, history.digits),
            entry_price=round(actual_entry, history.digits),
            stop_loss=round(stop_loss, history.digits),
            take_profit=round(take_profit, history.digits),
            raw_exit_price=round(simulated.raw_exit_price, history.digits),
            exit_price=round(simulated.exit_price, history.digits),
            stop_distance_atr=round(stop_distance / signal.atr, 4),
            exit_reason=simulated.exit_reason,
            holding_candles=holding,
            gross_result_r=round(gross_r, 4),
            execution_cost_r=round(execution_cost, 4),
            commission_r=round(request.commission_r, 4),
            swap_r=round(swap_r, 4),
            total_cost_r=round(total_cost, 4),
            net_result_r=round(net_r, 4),
            same_candle_collision=simulated.same_candle_collision,
        )
        trades.append(trade)

        if trade.net_result_r < 0.0:
            consecutive_losses += 1
            pause = request.cooldown_candles_after_loss
            if consecutive_losses >= request.pause_after_consecutive_losses:
                pause += request.loss_streak_pause_candles
                consecutive_losses = 0
        else:
            consecutive_losses = 0
            pause = 0

        index = simulated.exit_index + 1 + pause

    metrics = _metrics(trades)
    warnings = [
        "Backtest-only mode is active. No MT5 order was sent.",
        "The backtest calls the same AI_RULES_V2_1_STRICT_MTF signal engine used by live analysis.",
        "Historical H1/H4 context is resampled only from candles available before each signal; future candles are not used.",
        "Historical spread is approximated by the configured value or current broker snapshot.",
        "Candle data cannot reveal intrabar order; a stop is recorded first when stop and target occur in one candle.",
        "Passing basic metrics only permits walk-forward testing; approved_for_demo remains false.",
    ]
    if used_fallback:
        warnings.append(f"MT5 reported zero spread; fallback {spread_points} points was used.")

    return StrategyV21BacktestResponse(
        symbol=history.symbol,
        timeframe=history.timeframe,
        data_source="MT5_COMPLETED_HISTORICAL_CANDLES",
        mt5_server=history.server,
        engine_version=ENGINE_VERSION,
        first_candle_at=candles[start].timestamp,
        last_candle_at=candles[-1].timestamp,
        candles_loaded=len(candles),
        signals_evaluated=signals_evaluated,
        qualified_signals=qualified_signals,
        rejected_signals=max(0, signals_evaluated - qualified_signals),
        rejection_counts=dict(rejection_counts),
        regime_counts=dict(regime_counts),
        setup_counts=dict(setup_counts),
        effective_spread_points=spread_points,
        point_size=history.point,
        digits=history.digits,
        minimum_confidence=request.minimum_confidence,
        take_profit_rr=request.take_profit_rr,
        max_holding_candles=request.max_holding_candles,
        stop_atr_floor=request.stop_atr_floor,
        stop_atr_ceiling=request.stop_atr_ceiling,
        session_filter=request.session_filter,
        metrics=metrics,
        by_direction=_diagnostics(trades, "direction"),
        by_entry_setup=_diagnostics(trades, "entry_setup"),
        by_exit_reason=_diagnostics(trades, "exit_reason"),
        eligible_for_walk_forward=metrics.basic_metrics_passed,
        approved_for_demo=False,
        mode="BACKTEST_ONLY",
        generated_at=datetime.now(timezone.utc),
        trades=trades,
        warnings=warnings,
    )
