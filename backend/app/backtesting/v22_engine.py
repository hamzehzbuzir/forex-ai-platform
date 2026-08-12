from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from app.ai.decision_engine_v22 import ENGINE_VERSION, StrategySignalV22, analyze_market_v22
from app.ai.feature_engine_v2 import resample_candles, timeframe_context_targets
from app.ai.indicators import exponential_moving_average
from app.schemas.ai_analysis import AIAnalysisRequest, Candle
from app.schemas.strategy_v22 import (
    DiagnosticRowV22,
    StrategyV22BacktestRequest,
    StrategyV22BacktestResponse,
    StrategyV22Metrics,
    StrategyV22Trade,
)
from app.services.mt5_history_service import MT5HistoryBatch, read_historical_candles

_FALLBACK_SPREAD_POINTS = 10.0


@dataclass(frozen=True, slots=True)
class SimulatedExitV22:
    exit_index: int
    raw_exit_price: float
    exit_price: float
    exit_reason: str
    same_candle_collision: bool
    final_stop_loss: float
    maximum_favorable_excursion_r: float
    maximum_adverse_excursion_r: float
    break_even_activated: bool
    trailing_activated: bool


def _effective_spread_points(
    history: MT5HistoryBatch,
    requested: float | None,
) -> tuple[float, str]:
    if requested is not None:
        return float(requested), "CONFIGURED"
    if history.current_spread_points > 0.0:
        return float(history.current_spread_points), "CURRENT_MT5_SNAPSHOT"
    return _FALLBACK_SPREAD_POINTS, "FALLBACK"


def _ema_at(candles: list[Candle], index: int, period: int = 26) -> float | None:
    start = max(0, index - max(period * 4, 80) + 1)
    closes = [candle.close for candle in candles[start:index + 1]]
    if len(closes) < period:
        return None
    return exponential_moving_average(closes, period)


def _actual_exit_price(
    *,
    direction: str,
    raw_exit: float,
    spread_price: float,
    slippage_price: float,
) -> float:
    return (
        raw_exit - slippage_price
        if direction == "BUY"
        else raw_exit + spread_price + slippage_price
    )


def _simulate_exit(
    *,
    candles: list[Candle],
    entry_index: int,
    end: int,
    direction: str,
    entry_price: float,
    initial_stop_loss: float,
    take_profit: float,
    risk_distance: float,
    spread_price: float,
    slippage_price: float,
    request: StrategyV22BacktestRequest,
) -> SimulatedExitV22:
    last_index = min(end - 1, entry_index + request.max_holding_candles - 1)
    dynamic_stop = initial_stop_loss
    stop_reason = "STOP_LOSS"
    break_even_activated = False
    trailing_activated = False
    mfe = 0.0
    mae = 0.0

    for index in range(entry_index, last_index + 1):
        candle = candles[index]
        if direction == "BUY":
            favorable = (candle.high - entry_price) / risk_distance
            adverse = (entry_price - candle.low) / risk_distance
            stop_hit = candle.low <= dynamic_stop
            take_hit = candle.high >= take_profit
            raw_stop = dynamic_stop
            raw_take = take_profit
        else:
            ask_high = candle.high + spread_price
            ask_low = candle.low + spread_price
            favorable = (entry_price - ask_low) / risk_distance
            adverse = (ask_high - entry_price) / risk_distance
            stop_hit = ask_high >= dynamic_stop
            take_hit = ask_low <= take_profit
            raw_stop = dynamic_stop - spread_price
            raw_take = take_profit - spread_price

        mfe = max(mfe, favorable)
        mae = max(mae, adverse)

        if stop_hit and take_hit:
            actual = _actual_exit_price(
                direction=direction,
                raw_exit=raw_stop,
                spread_price=spread_price,
                slippage_price=slippage_price,
            )
            return SimulatedExitV22(
                index, raw_stop, actual, stop_reason, True, dynamic_stop,
                round(mfe, 4), round(mae, 4), break_even_activated, trailing_activated,
            )
        if stop_hit:
            actual = _actual_exit_price(
                direction=direction,
                raw_exit=raw_stop,
                spread_price=spread_price,
                slippage_price=slippage_price,
            )
            return SimulatedExitV22(
                index, raw_stop, actual, stop_reason, False, dynamic_stop,
                round(mfe, 4), round(mae, 4), break_even_activated, trailing_activated,
            )
        if take_hit:
            actual = _actual_exit_price(
                direction=direction,
                raw_exit=raw_take,
                spread_price=spread_price,
                slippage_price=slippage_price,
            )
            return SimulatedExitV22(
                index, raw_take, actual, "TAKE_PROFIT", False, dynamic_stop,
                round(mfe, 4), round(mae, 4), break_even_activated, trailing_activated,
            )

        holding = index - entry_index + 1
        if request.enable_trend_invalidation and holding >= request.invalidation_min_candles and index >= 1:
            ema_now = _ema_at(candles, index, 26)
            ema_previous = _ema_at(candles, index - 1, 26)
            previous = candles[index - 1]
            if ema_now is not None and ema_previous is not None:
                invalid = (
                    direction == "BUY"
                    and candle.close < ema_now
                    and previous.close < ema_previous
                    and candle.close < candle.open
                ) or (
                    direction == "SELL"
                    and candle.close > ema_now
                    and previous.close > ema_previous
                    and candle.close > candle.open
                )
                if invalid:
                    raw_exit = candle.close
                    actual = _actual_exit_price(
                        direction=direction,
                        raw_exit=raw_exit,
                        spread_price=spread_price,
                        slippage_price=slippage_price,
                    )
                    return SimulatedExitV22(
                        index, raw_exit, actual, "TREND_INVALIDATION", False, dynamic_stop,
                        round(mfe, 4), round(mae, 4), break_even_activated, trailing_activated,
                    )

        # Management updates become active only for the next candle. This avoids
        # using the current candle's high/low to move a stop retroactively.
        if request.enable_break_even and mfe >= request.break_even_trigger_r:
            if direction == "BUY":
                candidate = entry_price + request.break_even_lock_r * risk_distance
                if candidate > dynamic_stop:
                    dynamic_stop = candidate
                    stop_reason = "BREAKEVEN_STOP"
                    break_even_activated = True
            else:
                candidate = entry_price - request.break_even_lock_r * risk_distance
                if candidate < dynamic_stop:
                    dynamic_stop = candidate
                    stop_reason = "BREAKEVEN_STOP"
                    break_even_activated = True

        if request.enable_trailing and mfe >= request.trailing_trigger_r:
            if direction == "BUY":
                candidate = candle.high - request.trailing_distance_r * risk_distance
                candidate = min(candidate, take_profit - 0.05 * risk_distance)
                if candidate > dynamic_stop:
                    dynamic_stop = candidate
                    stop_reason = "TRAILING_STOP"
                    trailing_activated = True
            else:
                candidate = (candle.low + spread_price) + request.trailing_distance_r * risk_distance
                candidate = max(candidate, take_profit + 0.05 * risk_distance)
                if candidate < dynamic_stop:
                    dynamic_stop = candidate
                    stop_reason = "TRAILING_STOP"
                    trailing_activated = True

    raw_exit = candles[last_index].close
    actual = _actual_exit_price(
        direction=direction,
        raw_exit=raw_exit,
        spread_price=spread_price,
        slippage_price=slippage_price,
    )
    return SimulatedExitV22(
        last_index, raw_exit, actual, "TIME_EXIT", False, dynamic_stop,
        round(mfe, 4), round(mae, 4), break_even_activated, trailing_activated,
    )


def _result_r(direction: str, entry: float, exit_price: float, risk_distance: float) -> float:
    if risk_distance <= 0.0:
        return 0.0
    return (
        (exit_price - entry) / risk_distance
        if direction == "BUY"
        else (entry - exit_price) / risk_distance
    )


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
    current = 0
    maximum = 0
    for result in results:
        if result < 0.0:
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0
    return maximum


def _metrics(trades: list[StrategyV22Trade]) -> StrategyV22Metrics:
    net = [trade.net_result_r for trade in trades]
    gross = [trade.gross_result_r for trade in trades]
    costs = [trade.total_cost_r for trade in trades]
    wins = sum(value > 0.0 for value in net)
    losses = sum(value < 0.0 for value in net)
    breakeven = len(net) - wins - losses
    profit = sum(value for value in net if value > 0.0)
    loss = abs(sum(value for value in net if value < 0.0))
    pf = profit / loss if loss > 0.0 else None
    net_r = sum(net)
    average_r = net_r / len(net) if net else 0.0
    drawdown = _maximum_drawdown(net)
    consecutive = _maximum_consecutive_losses(net)
    passed = (
        len(net) >= 80
        and net_r > 0.0
        and average_r >= 0.08
        and pf is not None
        and pf >= 1.30
        and drawdown <= 8.0
        and consecutive <= 5
    )
    return StrategyV22Metrics(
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
        profit_factor=round(pf, 4) if pf is not None else None,
        maximum_drawdown_r=drawdown,
        maximum_consecutive_losses=consecutive,
        basic_metrics_passed=passed,
    )


def _diagnostics(trades: list[StrategyV22Trade], attribute: str) -> list[DiagnosticRowV22]:
    groups: dict[str, list[StrategyV22Trade]] = defaultdict(list)
    for trade in trades:
        groups[str(getattr(trade, attribute))].append(trade)
    rows: list[DiagnosticRowV22] = []
    for key, group in sorted(groups.items()):
        results = [trade.net_result_r for trade in group]
        wins = sum(value > 0.0 for value in results)
        losses = sum(value < 0.0 for value in results)
        profit = sum(value for value in results if value > 0.0)
        loss = abs(sum(value for value in results if value < 0.0))
        pf = profit / loss if loss > 0.0 else None
        rows.append(DiagnosticRowV22(
            key=key,
            trades=len(group),
            wins=wins,
            losses=losses,
            win_rate=round(wins / len(group) * 100.0, 2) if group else 0.0,
            net_r=round(sum(results), 4),
            profit_factor=round(pf, 4) if pf is not None else None,
        ))
    return rows


def _historical_context(window: list[Candle], timeframe: str) -> dict[str, list[Candle]]:
    return {
        target: resample_candles(window, target)
        for target in timeframe_context_targets(timeframe)
    }


def _stop_and_target(
    *,
    signal: StrategySignalV22,
    direction: str,
    actual_entry: float,
    request: StrategyV22BacktestRequest,
) -> tuple[float, float, float]:
    atr = signal.atr
    floor = max(request.stop_atr_floor, signal.recommended_stop_atr_floor)
    ceiling = min(request.stop_atr_ceiling, signal.recommended_stop_atr_ceiling)
    if floor >= ceiling:
        ceiling = floor + 0.20

    if direction == "BUY":
        floor_stop = actual_entry - atr * floor
        swing_stop = signal.recent_swing_low - atr * request.swing_buffer_atr
        candidate = min(floor_stop, swing_stop)
        stop_loss = max(candidate, actual_entry - atr * ceiling)
        distance = actual_entry - stop_loss
        take_profit = actual_entry + distance * request.take_profit_rr
    else:
        floor_stop = actual_entry + atr * floor
        swing_stop = signal.recent_swing_high + atr * request.swing_buffer_atr
        candidate = max(floor_stop, swing_stop)
        stop_loss = min(candidate, actual_entry + atr * ceiling)
        distance = stop_loss - actual_entry
        take_profit = actual_entry - distance * request.take_profit_rr
    return stop_loss, take_profit, distance


def run_mt5_backtest_v22(request: StrategyV22BacktestRequest) -> StrategyV22BacktestResponse:
    history = read_historical_candles(
        symbol=request.symbol,
        timeframe=request.timeframe,
        count=request.candle_count,
    )
    candles = history.candles
    start = request.warmup_candles
    end = len(candles)
    spread_points, spread_source = _effective_spread_points(history, request.spread_points)
    spread_price = spread_points * history.point
    slippage_price = request.slippage_points * history.point

    trades: list[StrategyV22Trade] = []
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
        signal = analyze_market_v22(payload)
        signals_evaluated += 1
        regime_counts[signal.market_regime] += 1
        setup_counts[signal.entry_setup] += 1

        if signal.entry_setup not in request.allowed_setups:
            rejection_counts["SETUP_DISABLED_BY_REQUEST"] += 1
            index += 1
            continue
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
        initial_stop, take_profit, risk_distance = _stop_and_target(
            signal=signal,
            direction=signal.decision,
            actual_entry=actual_entry,
            request=request,
        )
        if risk_distance <= 0.0:
            rejection_counts["INVALID_STOP_DISTANCE"] += 1
            index += 1
            continue

        simulated = _simulate_exit(
            candles=candles,
            entry_index=index,
            end=end,
            direction=signal.decision,
            entry_price=actual_entry,
            initial_stop_loss=initial_stop,
            take_profit=take_profit,
            risk_distance=risk_distance,
            spread_price=spread_price,
            slippage_price=slippage_price,
            request=request,
        )
        holding = simulated.exit_index - index + 1
        gross_r = _result_r(signal.decision, raw_entry, simulated.raw_exit_price, risk_distance)
        execution_r = _result_r(signal.decision, actual_entry, simulated.exit_price, risk_distance)
        execution_cost = max(0.0, gross_r - execution_r)
        swap_r = request.swap_r_per_candle * holding
        total_cost = execution_cost + request.commission_r + swap_r
        net_r = gross_r - total_cost

        trade = StrategyV22Trade(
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
            initial_stop_loss=round(initial_stop, history.digits),
            final_stop_loss=round(simulated.final_stop_loss, history.digits),
            take_profit=round(take_profit, history.digits),
            raw_exit_price=round(simulated.raw_exit_price, history.digits),
            exit_price=round(simulated.exit_price, history.digits),
            stop_distance_atr=round(risk_distance / signal.atr, 4),
            exit_reason=simulated.exit_reason,
            holding_candles=holding,
            gross_result_r=round(gross_r, 4),
            execution_cost_r=round(execution_cost, 4),
            commission_r=round(request.commission_r, 4),
            swap_r=round(swap_r, 4),
            total_cost_r=round(total_cost, 4),
            net_result_r=round(net_r, 4),
            maximum_favorable_excursion_r=simulated.maximum_favorable_excursion_r,
            maximum_adverse_excursion_r=simulated.maximum_adverse_excursion_r,
            break_even_activated=simulated.break_even_activated,
            trailing_activated=simulated.trailing_activated,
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
        "The backtest calls the same AI_RULES_V2_2_PULLBACK_MANAGED signal engine used by V2.2 analysis.",
        "H1/H4 context is formed only from candles available before each signal.",
        "Configured/current spread is a constant approximation, not historical tick spread.",
        "Stop is recorded first when stop and target are both touched within one candle.",
        "Trade-management changes become active on the next candle to reduce look-ahead bias.",
        "approved_for_demo remains false even if basic metrics pass.",
    ]

    return StrategyV22BacktestResponse(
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
        spread_source=spread_source,
        point_size=history.point,
        digits=history.digits,
        minimum_confidence=request.minimum_confidence,
        allowed_setups=request.allowed_setups,
        take_profit_rr=request.take_profit_rr,
        max_holding_candles=request.max_holding_candles,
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
