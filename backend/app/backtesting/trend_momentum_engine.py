from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from app.ai.trend_momentum_engine import (
    ENGINE_VERSION,
    TrendMomentumSignal,
    analyze_trend_momentum,
    resample_candles,
)
from app.schemas.ai_analysis import Candle
from app.schemas.trend_momentum import (
    TrendMomentumBacktestRequest,
    TrendMomentumBacktestResponse,
    TrendMomentumDiagnosticRow,
    TrendMomentumMetrics,
    TrendMomentumTrade,
)
from app.services.mt5_history_service import MT5HistoryBatch, read_historical_candles

_FALLBACK_SPREAD_POINTS = 20.0


@dataclass(frozen=True, slots=True)
class _SimulatedExit:
    exit_index: int
    raw_exit_price: float
    exit_price: float
    exit_reason: str
    same_candle_collision: bool
    final_stop: float
    maximum_favorable_excursion_r: float
    maximum_adverse_excursion_r: float


def _effective_spread(history: MT5HistoryBatch, requested: float | None) -> tuple[float, str]:
    if requested is not None:
        return float(requested), "CONFIGURED"
    current = float(getattr(history, "current_spread_points", 0.0) or 0.0)
    if current > 0.0:
        return current, "CURRENT_MT5"
    return _FALLBACK_SPREAD_POINTS, "FALLBACK"


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    current = sum(values[:period]) / period
    multiplier = 2.0 / (period + 1.0)
    for value in values[period:]:
        current = (value - current) * multiplier + current
    return current


def _atr(candles: list[Candle], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    true_ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            true_ranges.append(candle.high - candle.low)
        else:
            previous_close = candles[index - 1].close
            true_ranges.append(max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            ))
    current = sum(true_ranges[:period]) / period
    for value in true_ranges[period:]:
        current = ((current * (period - 1)) + value) / period
    return current


def _session_name(timestamp: datetime) -> str:
    hour = timestamp.hour
    if 0 <= hour < 7:
        return "ASIA"
    if 7 <= hour < 12:
        return "LONDON"
    if 12 <= hour < 16:
        return "OVERLAP"
    if 16 <= hour < 21:
        return "NEW_YORK"
    return "OFF_HOURS"


def _actual_exit_price(direction: str, raw_exit: float, spread_price: float, slippage_price: float) -> float:
    if direction == "BUY":
        return raw_exit - slippage_price
    return raw_exit + spread_price + slippage_price


def _result_r(direction: str, entry: float, exit_price: float, risk_distance: float) -> float:
    if risk_distance <= 0.0:
        return 0.0
    if direction == "BUY":
        return (exit_price - entry) / risk_distance
    return (entry - exit_price) / risk_distance


def _stop_and_target(
    *,
    signal: TrendMomentumSignal,
    direction: str,
    actual_entry: float,
    request: TrendMomentumBacktestRequest,
) -> tuple[float, float | None, float]:
    atr_value = signal.atr
    if atr_value <= 0.0:
        raise ValueError("ATR must be positive.")

    if direction == "BUY":
        atr_stop = actual_entry - request.stop_atr_multiplier * atr_value
        swing_stop = signal.recent_swing_low - request.swing_buffer_atr * atr_value
        candidate = min(atr_stop, swing_stop)
        stop_loss = max(candidate, actual_entry - request.maximum_stop_atr * atr_value)
        distance = actual_entry - stop_loss
        take_profit = None if request.exit_mode == "ATR_TRAIL" else actual_entry + request.take_profit_rr * distance
    else:
        atr_stop = actual_entry + request.stop_atr_multiplier * atr_value
        swing_stop = signal.recent_swing_high + request.swing_buffer_atr * atr_value
        candidate = max(atr_stop, swing_stop)
        stop_loss = min(candidate, actual_entry + request.maximum_stop_atr * atr_value)
        distance = stop_loss - actual_entry
        take_profit = None if request.exit_mode == "ATR_TRAIL" else actual_entry - request.take_profit_rr * distance

    return stop_loss, take_profit, distance


def _simulate_exit(
    *,
    candles: list[Candle],
    entry_index: int,
    direction: str,
    initial_stop: float,
    take_profit: float | None,
    actual_entry: float,
    risk_distance: float,
    spread_price: float,
    slippage_price: float,
    request: TrendMomentumBacktestRequest,
) -> _SimulatedExit:
    last_index = min(len(candles) - 1, entry_index + request.max_holding_candles - 1)
    dynamic_stop = initial_stop
    stop_reason = "STOP_LOSS"
    mfe = 0.0
    mae = 0.0

    for index in range(entry_index, last_index + 1):
        candle = candles[index]
        if direction == "BUY":
            favorable = max(0.0, candle.high - actual_entry) / risk_distance
            adverse = max(0.0, actual_entry - candle.low) / risk_distance
            stop_hit = candle.low <= dynamic_stop
            take_hit = take_profit is not None and candle.high >= take_profit
            raw_stop = dynamic_stop
            raw_take = take_profit
        else:
            ask_high = candle.high + spread_price
            ask_low = candle.low + spread_price
            favorable = max(0.0, actual_entry - ask_low) / risk_distance
            adverse = max(0.0, ask_high - actual_entry) / risk_distance
            stop_hit = ask_high >= dynamic_stop
            take_hit = take_profit is not None and ask_low <= take_profit
            raw_stop = dynamic_stop - spread_price
            raw_take = None if take_profit is None else take_profit - spread_price

        mfe = max(mfe, favorable)
        mae = max(mae, adverse)

        if stop_hit and take_hit:
            actual = _actual_exit_price(direction, raw_stop, spread_price, slippage_price)
            return _SimulatedExit(index, raw_stop, actual, stop_reason, True, dynamic_stop, round(mfe, 4), round(mae, 4))
        if stop_hit:
            actual = _actual_exit_price(direction, raw_stop, spread_price, slippage_price)
            return _SimulatedExit(index, raw_stop, actual, stop_reason, False, dynamic_stop, round(mfe, 4), round(mae, 4))
        if take_hit and raw_take is not None:
            actual = _actual_exit_price(direction, raw_take, spread_price, slippage_price)
            return _SimulatedExit(index, raw_take, actual, "TAKE_PROFIT", False, dynamic_stop, round(mfe, 4), round(mae, 4))

        # Exit after two closes through EMA20. The update is evaluated only at
        # candle close, so it cannot use future information.
        if request.enable_trend_invalidation and index >= entry_index + 2:
            closes = [item.close for item in candles[max(0, index - 80): index + 1]]
            previous_closes = closes[:-1]
            ema_now = _ema(closes, 20)
            ema_previous = _ema(previous_closes, 20)
            previous = candles[index - 1]
            invalid = False
            if ema_now is not None and ema_previous is not None:
                if direction == "BUY":
                    invalid = candle.close < ema_now and previous.close < ema_previous
                else:
                    invalid = (candle.close + spread_price) > ema_now and (previous.close + spread_price) > ema_previous
            if invalid:
                raw_exit = candle.close
                actual = _actual_exit_price(direction, raw_exit, spread_price, slippage_price)
                return _SimulatedExit(index, raw_exit, actual, "TREND_INVALIDATION", False, dynamic_stop, round(mfe, 4), round(mae, 4))

        # Stop changes activate on the next candle, preventing retroactive use
        # of the current candle's range.
        if request.enable_break_even and mfe >= request.break_even_trigger_r:
            if direction == "BUY":
                candidate = actual_entry + request.break_even_lock_r * risk_distance
                if candidate > dynamic_stop:
                    dynamic_stop = candidate
                    stop_reason = "BREAKEVEN_STOP"
            else:
                candidate = actual_entry - request.break_even_lock_r * risk_distance
                if candidate < dynamic_stop:
                    dynamic_stop = candidate
                    stop_reason = "BREAKEVEN_STOP"

        if request.exit_mode in {"ATR_TRAIL", "HYBRID"} and mfe >= request.trailing_trigger_r:
            atr_value = _atr(candles[max(0, index - 80): index + 1], 14)
            if atr_value is not None and atr_value > 0.0:
                if direction == "BUY":
                    candidate = candle.high - request.trailing_atr_multiplier * atr_value
                    if take_profit is not None:
                        candidate = min(candidate, take_profit - 0.05 * risk_distance)
                    if candidate > dynamic_stop:
                        dynamic_stop = candidate
                        stop_reason = "TRAILING_STOP"
                else:
                    candidate = (candle.low + spread_price) + request.trailing_atr_multiplier * atr_value
                    if take_profit is not None:
                        candidate = max(candidate, take_profit + 0.05 * risk_distance)
                    if candidate < dynamic_stop:
                        dynamic_stop = candidate
                        stop_reason = "TRAILING_STOP"

    raw_exit = candles[last_index].close
    actual = _actual_exit_price(direction, raw_exit, spread_price, slippage_price)
    return _SimulatedExit(last_index, raw_exit, actual, "TIME_EXIT", False, dynamic_stop, round(mfe, 4), round(mae, 4))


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


def _metrics(trades: list[TrendMomentumTrade]) -> TrendMomentumMetrics:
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
        len(net) >= 100
        and net_r > 0.0
        and average_r >= 0.08
        and profit_factor is not None
        and profit_factor >= 1.30
        and drawdown <= 8.0
        and consecutive <= 5
    )
    return TrendMomentumMetrics(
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


def _diagnostics(trades: list[TrendMomentumTrade], attribute: str) -> list[TrendMomentumDiagnosticRow]:
    groups: dict[str, list[TrendMomentumTrade]] = defaultdict(list)
    for trade in trades:
        groups[str(getattr(trade, attribute))].append(trade)
    rows: list[TrendMomentumDiagnosticRow] = []
    for key, group in sorted(groups.items()):
        values = [trade.net_result_r for trade in group]
        wins = sum(value > 0.0 for value in values)
        losses = sum(value < 0.0 for value in values)
        profit = sum(value for value in values if value > 0.0)
        loss = abs(sum(value for value in values if value < 0.0))
        pf = profit / loss if loss > 0.0 else None
        rows.append(TrendMomentumDiagnosticRow(
            key=key,
            trades=len(group),
            wins=wins,
            losses=losses,
            win_rate=round(wins / len(group) * 100.0, 2) if group else 0.0,
            net_r=round(sum(values), 4),
            profit_factor=round(pf, 4) if pf is not None else None,
        ))
    return rows


def run_trend_momentum_backtest(
    request: TrendMomentumBacktestRequest,
    history: MT5HistoryBatch | None = None,
) -> TrendMomentumBacktestResponse:
    if history is None:
        history = read_historical_candles(
            symbol=request.symbol,
            timeframe=request.timeframe,
            count=request.candle_count,
        )
    else:
        if history.symbol.upper() != request.symbol.upper():
            raise ValueError(
                f"Frozen snapshot symbol {history.symbol} does not match {request.symbol}."
            )
        if history.timeframe.upper() != request.timeframe.upper():
            raise ValueError(
                f"Frozen snapshot timeframe {history.timeframe} does not match {request.timeframe}."
            )
        if request.warmup_candles >= len(history.candles):
            raise ValueError("warmup_candles must be lower than the frozen snapshot size.")
    candles = history.candles
    point = float(getattr(history, "point", 0.0) or 0.0)
    digits = int(getattr(history, "digits", 5) or 5)
    if point <= 0.0:
        raise ValueError("MT5 symbol point metadata is unavailable. Reinstall Backtesting V2 first.")

    spread_points, spread_source = _effective_spread(history, request.spread_points)
    spread_price = spread_points * point
    slippage_price = request.slippage_points * point

    trades: list[TrendMomentumTrade] = []
    rejection_counts: Counter[str] = Counter()
    signals_evaluated = 0
    qualified_signals = 0
    consecutive_losses = 0
    index = request.warmup_candles

    context_window_size = {"M5": 3000, "M15": 1400, "M30": 900}[history.timeframe]

    while index < len(candles):
        signal_index = index - 1
        primary_start = max(0, signal_index - context_window_size + 1)
        window = candles[primary_start: signal_index + 1]
        signals_evaluated += 1

        # Cheap no-lookahead prefilter. Full indicator/MTF analysis is only
        # needed when the latest close is already outside the prior Donchian
        # range. This keeps 5,000-candle research runs practical.
        if len(window) < request.breakout_lookback + 2:
            rejection_counts["PRIMARY_HISTORY_NOT_READY"] += 1
            index += 1
            continue
        latest = window[-1]
        previous_range = window[-(request.breakout_lookback + 1):-1]
        range_high = max(item.high for item in previous_range)
        range_low = min(item.low for item in previous_range)
        if latest.close <= range_high and latest.close >= range_low:
            rejection_counts["NO_DONCHIAN_BREAKOUT"] += 1
            index += 1
            continue

        h1 = resample_candles(window, "H1")
        h4 = resample_candles(window, "H4")

        try:
            signal = analyze_trend_momentum(
                symbol=history.symbol,
                timeframe=history.timeframe,
                candles=window,
                context_candles={"H1": h1, "H4": h4},
                point_size=point,
                spread_points=spread_points,
                minimum_confidence=request.minimum_confidence,
                breakout_lookback=request.breakout_lookback,
                breakout_buffer_atr=request.breakout_buffer_atr,
                adx_minimum=request.adx_minimum,
                minimum_body_atr=request.minimum_body_atr,
                minimum_efficiency_ratio=request.minimum_efficiency_ratio,
                maximum_spread_atr_ratio=request.maximum_spread_atr_ratio,
                session_filter=request.session_filter,
            )
        except ValueError as exc:
            rejection_counts[f"INDICATOR_NOT_READY:{str(exc)}"] += 1
            index += 1
            continue

        if not signal.threshold_passed or signal.decision not in {"BUY", "SELL"}:
            rejection_counts.update(signal.rejection_codes or ["UNQUALIFIED"])
            index += 1
            continue

        signal_session = _session_name(signal.latest_candle_at)
        if signal.decision not in request.allowed_directions:
            rejection_counts[f"DIRECTION_DISABLED:{signal.decision}"] += 1
            index += 1
            continue
        if signal_session not in request.allowed_sessions:
            rejection_counts[f"SESSION_DISABLED:{signal_session}"] += 1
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
        stop_loss, take_profit, risk_distance = _stop_and_target(
            signal=signal,
            direction=signal.decision,
            actual_entry=actual_entry,
            request=request,
        )
        if risk_distance <= 0.0:
            rejection_counts["INVALID_RISK_DISTANCE"] += 1
            index += 1
            continue

        simulated = _simulate_exit(
            candles=candles,
            entry_index=index,
            direction=signal.decision,
            initial_stop=stop_loss,
            take_profit=take_profit,
            actual_entry=actual_entry,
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
        net_r = execution_r - request.commission_r - swap_r

        trade = TrendMomentumTrade(
            number=len(trades) + 1,
            direction=signal.decision,
            setup="DONCHIAN_BREAKOUT",
            confidence=round(signal.confidence, 2),
            signal_at=signal.latest_candle_at,
            entry_at=entry_candle.timestamp,
            exit_at=candles[simulated.exit_index].timestamp,
            session=signal_session,
            raw_entry_price=round(raw_entry, digits),
            entry_price=round(actual_entry, digits),
            initial_stop_loss=round(stop_loss, digits),
            final_stop_loss=round(simulated.final_stop, digits),
            take_profit=round(take_profit, digits) if take_profit is not None else None,
            raw_exit_price=round(simulated.raw_exit_price, digits),
            exit_price=round(simulated.exit_price, digits),
            exit_reason=simulated.exit_reason,
            holding_candles=holding,
            stop_distance_atr=round(risk_distance / signal.atr, 4),
            gross_result_r=round(gross_r, 4),
            execution_cost_r=round(execution_cost, 4),
            commission_r=round(request.commission_r, 4),
            swap_r=round(swap_r, 4),
            total_cost_r=round(total_cost, 4),
            net_result_r=round(net_r, 4),
            maximum_favorable_excursion_r=simulated.maximum_favorable_excursion_r,
            maximum_adverse_excursion_r=simulated.maximum_adverse_excursion_r,
            same_candle_collision=simulated.same_candle_collision,
        )
        trades.append(trade)

        pause = request.cooldown_candles_after_trade
        if trade.net_result_r < 0.0:
            consecutive_losses += 1
            pause += request.cooldown_candles_after_loss
            if consecutive_losses >= request.pause_after_consecutive_losses:
                pause += request.loss_streak_pause_candles
                consecutive_losses = 0
        else:
            consecutive_losses = 0

        index = simulated.exit_index + 1 + pause

    metrics = _metrics(trades)
    warnings = [
        "Research backtest only. No MT5 order function is called.",
        "The live analysis and historical test use the same TREND_MOMENTUM_MTF_V1 signal function.",
        "H1 and H4 historical context is resampled only from candles available before each signal.",
        "Configured or current MT5 spread is applied as a constant approximation; historical tick spread is not available.",
        "Stop is recorded first when stop and target occur inside the same candle.",
        "Passing basic metrics only allows walk-forward research; approved_for_demo remains false.",
    ]
    if spread_source == "FALLBACK":
        warnings.append(f"MT5 spread metadata was unavailable; fallback {spread_points} points was used.")

    return TrendMomentumBacktestResponse(
        symbol=history.symbol,
        timeframe=history.timeframe,
        data_source="MT5_COMPLETED_HISTORICAL_CANDLES",
        mt5_server=history.server,
        engine_version=ENGINE_VERSION,
        first_candle_at=candles[request.warmup_candles].timestamp,
        last_candle_at=candles[-1].timestamp,
        candles_loaded=len(candles),
        signals_evaluated=signals_evaluated,
        qualified_signals=qualified_signals,
        rejected_signals=max(0, signals_evaluated - qualified_signals),
        rejection_counts=dict(rejection_counts),
        effective_spread_points=round(spread_points, 4),
        spread_source=spread_source,
        point_size=point,
        digits=digits,
        allowed_directions=request.allowed_directions,
        allowed_sessions=request.allowed_sessions,
        minimum_confidence=request.minimum_confidence,
        breakout_lookback=request.breakout_lookback,
        session_filter=request.session_filter,
        exit_mode=request.exit_mode,
        metrics=metrics,
        by_direction=_diagnostics(trades, "direction"),
        by_exit_reason=_diagnostics(trades, "exit_reason"),
        by_session=_diagnostics(trades, "session"),
        eligible_for_walk_forward=metrics.basic_metrics_passed,
        approved_for_demo=False,
        mode="BACKTEST_ONLY",
        generated_at=datetime.now(timezone.utc),
        trades=trades,
        warnings=warnings,
    )
