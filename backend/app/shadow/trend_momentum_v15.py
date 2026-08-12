from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.ai.trend_momentum_engine import (
    ENGINE_VERSION,
    analyze_trend_momentum,
    resample_candles,
)
from app.integrations.mt5 import mt5
from app.risk.engine_v16 import RiskEngineV16, RiskEvaluationInputV16
from app.schemas.ai_analysis import Candle
from app.services.mt5_history_service import (
    MT5HistoryBatch,
    read_historical_candles,
)

SHADOW_VERSION = "TREND_MOMENTUM_SHADOW_RISK_V1.7"
RISK_INTEGRATION_VERSION = "FOREXAI_SHADOW_RISK_INTEGRATION_V1.7"
RISK_PER_TRADE_PERCENT = Decimal("0.50")
SYMBOL = "EURUSD"
TIMEFRAME = "M15"
ALLOWED_SESSIONS = {"LONDON", "OVERLAP"}
HISTORY_COUNT = 1500
CONTEXT_WINDOW = 1400

# Locked research candidate. Do not optimize these values in Shadow Mode.
MINIMUM_CONFIDENCE = 70.0
BREAKOUT_LOOKBACK = 15
BREAKOUT_BUFFER_ATR = 0.03
ADX_MINIMUM = 20.0
MINIMUM_BODY_ATR = 0.22
MINIMUM_EFFICIENCY_RATIO = 0.20
MAXIMUM_SPREAD_ATR_RATIO = 0.15
CONFIGURED_SPREAD_POINTS = 10.0
SLIPPAGE_POINTS = 2.0
COMMISSION_R = 0.02

STOP_ATR_MULTIPLIER = 1.80
MAXIMUM_STOP_ATR = 2.60
SWING_BUFFER_ATR = 0.10
TAKE_PROFIT_RR = 2.25
MAX_HOLDING_CANDLES = 32
BREAK_EVEN_TRIGGER_R = 1.0
BREAK_EVEN_LOCK_R = 0.05
TRAILING_TRIGGER_R = 1.35
TRAILING_ATR_MULTIPLIER = 1.20

COOLDOWN_AFTER_TRADE = 2
COOLDOWN_AFTER_LOSS = 6
PAUSE_AFTER_CONSECUTIVE_LOSSES = 3
LOSS_STREAK_PAUSE_CANDLES = 24


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat() if value else None


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value
    return value


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[2]


def shadow_data_dir() -> Path:
    configured = os.getenv("FOREXAI_SHADOW_DATA_DIR", "").strip()
    path = Path(configured) if configured else _backend_root() / "data" / "shadow_mode"
    path.mkdir(parents=True, exist_ok=True)
    return path


def shadow_paths() -> dict[str, Path]:
    root = shadow_data_dir()
    return {
        "root": root,
        "state": root / "trend_momentum_v15_state.json",
        "events": root / "trend_momentum_v15_events.jsonl",
        "trades": root / "trend_momentum_v15_trades.jsonl",
        "lock": root / "trend_momentum_v15_runner.lock",
    }


def default_state() -> dict[str, Any]:
    return {
        "version": SHADOW_VERSION,
        "mode": "SHADOW_BAR_CLOSE",
        "runner_status": "STOPPED",
        "process_id": None,
        "started_at": None,
        "stopped_at": None,
        "heartbeat_at": None,
        "poll_seconds": None,
        "last_error": None,
        "last_processed_candle_at": None,
        "strategy": {
            "engine_version": ENGINE_VERSION,
            "symbol": SYMBOL,
            "timeframe": TIMEFRAME,
            "direction": "BUY_ONLY",
            "sessions": sorted(ALLOWED_SESSIONS),
            "breakout_lookback": BREAKOUT_LOOKBACK,
            "exit_mode": "HYBRID",
            "minimum_confidence": MINIMUM_CONFIDENCE,
            "configured_spread_points": CONFIGURED_SPREAD_POINTS,
            "slippage_points": SLIPPAGE_POINTS,
            "commission_r": COMMISSION_R,
            "parameters_locked": True,
        },
        "safety": {
            "trade_order_execution": False,
            "demo_approved": False,
            "live_approved": False,
            "automatic_retraining": False,
            "maximum_position_count": 1,
        },
        "risk_engine": {
            "integration_version": RISK_INTEGRATION_VERSION,
            "core_version": RiskEngineV16.VERSION,
            "mode": "SHADOW_CALCULATION_ONLY",
            "integrated": True,
            "order_execution_enabled": False,
            "evaluations": 0,
            "approvals": 0,
            "rejections": 0,
            "last_evaluation": None,
        },
        "market": {
            "server": None,
            "resolved_symbol": None,
            "point": None,
            "digits": None,
            "observed_spread_points": None,
            "effective_spread_points": None,
            "timestamp_mode": None,
            "server_timezone": None,
            "detected_offset_hours": None,
            "latest_completed_candle_at": None,
        },
        "last_analysis": None,
        "pending_signal": None,
        "open_trade": None,
        "cooldown_remaining_candles": 0,
        "consecutive_losses": 0,
        "counters": {
            "completed_candles_processed": 0,
            "analyses": 0,
            "qualified_signals": 0,
            "virtual_trades_opened": 0,
            "virtual_trades_closed": 0,
        },
        "performance": {
            "results_r": [],
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "breakeven": 0,
            "win_rate": 0.0,
            "net_r": 0.0,
            "average_r": 0.0,
            "profit_factor": None,
            "maximum_drawdown_r": 0.0,
            "maximum_consecutive_losses": 0,
            "shadow_sample_complete": False,
            "shadow_quality_passed": False,
            "eligible_for_demo_review": False,
            "demo_approved": False,
        },
        "warnings": [
            "Shadow Mode uses completed M15 candle data and never sends a broker trade order.",
            "Virtual entries occur at the next candle open and are evaluated bar by bar.",
            "The current MT5 spread is used as an approximation when replaying candles missed while the runner was offline.",
            "Risk Engine V1.6 sizes virtual trades at up to 0.50% equity risk; no broker order is sent.",
            "Passing Shadow Mode permits manual Demo review only; it does not enable Demo or Live execution.",
        ],
    }


def load_state() -> dict[str, Any]:
    path = shadow_paths()["state"]
    if not path.exists():
        return default_state()
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_state()
    base = default_state()
    base.update(loaded)
    return base


def save_state(state: dict[str, Any]) -> None:
    path = shadow_paths()["state"]
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(_json_safe(state), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)


def _append_jsonl(path: Path, item: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(_json_safe(item), ensure_ascii=False) + "\n")


def append_event(event_type: str, payload: dict[str, Any]) -> None:
    event = {
        "event_id": str(uuid4()),
        "event_type": event_type,
        "recorded_at": _iso(_utc_now()),
        **payload,
    }
    _append_jsonl(shadow_paths()["events"], event)


def append_trade(trade: dict[str, Any]) -> None:
    _append_jsonl(shadow_paths()["trades"], trade)


def read_jsonl_tail(kind: str, limit: int = 100) -> list[dict[str, Any]]:
    if kind not in {"events", "trades"}:
        raise ValueError("kind must be events or trades")
    path = shadow_paths()[kind]
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    rows: list[dict[str, Any]] = []
    for line in lines[-max(1, min(limit, 1000)):]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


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
    ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            ranges.append(candle.high - candle.low)
        else:
            previous_close = candles[index - 1].close
            ranges.append(max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            ))
    current = sum(ranges[:period]) / period
    for value in ranges[period:]:
        current = ((current * (period - 1)) + value) / period
    return current


def _session_name(timestamp: datetime) -> str:
    hour = timestamp.astimezone(timezone.utc).hour
    if 0 <= hour < 7:
        return "ASIA"
    if 7 <= hour < 12:
        return "LONDON"
    if 12 <= hour < 16:
        return "OVERLAP"
    if 16 <= hour < 21:
        return "NEW_YORK"
    return "OFF_HOURS"


def _maximum_drawdown(values: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    maximum = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        maximum = max(maximum, peak - equity)
    return maximum


def _maximum_loss_streak(values: list[float]) -> int:
    current = 0
    maximum = 0
    for value in values:
        if value < -1e-12:
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0
    return maximum


def update_performance(state: dict[str, Any]) -> None:
    performance = state["performance"]
    values = [float(item) for item in performance.get("results_r", [])]
    wins = sum(value > 1e-12 for value in values)
    losses = sum(value < -1e-12 for value in values)
    breakeven = len(values) - wins - losses
    gross_profit = sum(value for value in values if value > 0.0)
    gross_loss = abs(sum(value for value in values if value < 0.0))
    net_r = sum(values)
    profit_factor = gross_profit / gross_loss if gross_loss > 1e-12 else None
    average_r = net_r / len(values) if values else 0.0
    drawdown = _maximum_drawdown(values)
    streak = _maximum_loss_streak(values)

    sample_complete = len(values) >= 30
    quality_passed = (
        sample_complete
        and net_r > 0.0
        and average_r >= 0.08
        and profit_factor is not None
        and profit_factor >= 1.30
        and drawdown <= 5.0
        and streak <= 5
    )

    performance.update({
        "trades": len(values),
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "win_rate": round((wins / len(values)) * 100.0, 2) if values else 0.0,
        "net_r": round(net_r, 4),
        "average_r": round(average_r, 4),
        "profit_factor": round(profit_factor, 4) if profit_factor is not None else None,
        "maximum_drawdown_r": round(drawdown, 4),
        "maximum_consecutive_losses": streak,
        "shadow_sample_complete": sample_complete,
        "shadow_quality_passed": quality_passed,
        "eligible_for_demo_review": quality_passed,
        "demo_approved": False,
    })


def _analyze_at(
    history: MT5HistoryBatch,
    index: int,
    effective_spread_points: float,
) -> Any:
    start = max(0, index - CONTEXT_WINDOW + 1)
    window = history.candles[start:index + 1]
    if len(window) < 900:
        raise ValueError("At least 900 completed M15 candles are required for MTF analysis.")
    return analyze_trend_momentum(
        symbol=history.symbol,
        timeframe=history.timeframe,
        candles=window,
        context_candles={
            "H1": resample_candles(window, "H1"),
            "H4": resample_candles(window, "H4"),
        },
        point_size=history.point,
        spread_points=effective_spread_points,
        minimum_confidence=MINIMUM_CONFIDENCE,
        breakout_lookback=BREAKOUT_LOOKBACK,
        breakout_buffer_atr=BREAKOUT_BUFFER_ATR,
        adx_minimum=ADX_MINIMUM,
        minimum_body_atr=MINIMUM_BODY_ATR,
        minimum_efficiency_ratio=MINIMUM_EFFICIENCY_RATIO,
        maximum_spread_atr_ratio=MAXIMUM_SPREAD_ATR_RATIO,
        session_filter="LONDON_NEW_YORK",
    )


def _pending_from_signal(signal: Any, session: str) -> dict[str, Any]:
    return {
        "signal_id": str(uuid4()),
        "signal_at": _iso(signal.latest_candle_at),
        "direction": "BUY",
        "session": session,
        "confidence": round(float(signal.confidence), 2),
        "atr": float(signal.atr),
        "recent_swing_low": float(signal.recent_swing_low),
        "recent_swing_high": float(signal.recent_swing_high),
        "breakout_level": signal.breakout_level,
        "breakout_distance_atr": float(signal.breakout_distance_atr),
        "reasons": list(signal.reasons),
        "learning_snapshot": _json_safe(signal.learning_snapshot),
        "status": "WAITING_NEXT_CANDLE_OPEN",
    }



def _safe_decimal(value: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(value))
    except (TypeError, ValueError, ArithmeticError):
        return Decimal(default)


def _shadow_daily_loss_percent() -> Decimal:
    today = _utc_now().date()
    daily_net_r = Decimal("0")

    for trade in read_jsonl_tail("trades", 1000):
        exit_at = _parse_iso(trade.get("exit_at"))
        if exit_at is None or exit_at.date() != today:
            continue
        daily_net_r += _safe_decimal(trade.get("net_result_r"))

    return max(
        Decimal("0"),
        -daily_net_r * RISK_PER_TRADE_PERCENT,
    )


def _risk_rejection(code: str, message: str) -> dict[str, Any]:
    return {
        "approved": False,
        "risk_amount": 0.0,
        "stop_distance": 0.0,
        "stop_ticks": 0.0,
        "risk_per_lot": 0.0,
        "raw_volume": 0.0,
        "approved_volume": 0.0,
        "estimated_risk_amount": 0.0,
        "estimated_risk_percent": 0.0,
        "rejection_codes": [code],
        "warnings": [message],
        "engine_version": RiskEngineV16.VERSION,
        "integration_version": RISK_INTEGRATION_VERSION,
        "calculation_only": True,
        "order_execution_enabled": False,
        "evaluated_at": _iso(_utc_now()),
    }


def _evaluate_shadow_risk(
    state: dict[str, Any],
    history: MT5HistoryBatch,
    pending: dict[str, Any],
    entry_price: float,
    stop_loss_price: float,
    effective_spread_points: float,
) -> dict[str, Any]:
    try:
        account = mt5.account_info()
        if account is None:
            return _risk_rejection(
                "MT5_ACCOUNT_INFO_UNAVAILABLE",
                f"MT5 account_info failed: {mt5.last_error()}",
            )

        symbol = mt5.symbol_info(history.symbol)
        if symbol is None:
            return _risk_rejection(
                "MT5_SYMBOL_INFO_UNAVAILABLE",
                f"MT5 symbol_info failed for {history.symbol}: {mt5.last_error()}",
            )

        tick_size = (
            float(getattr(symbol, "trade_tick_size", 0.0) or 0.0)
            or float(getattr(symbol, "point", 0.0) or 0.0)
            or float(history.point)
        )
        tick_value = (
            float(getattr(symbol, "trade_tick_value_loss", 0.0) or 0.0)
            or float(getattr(symbol, "trade_tick_value", 0.0) or 0.0)
            or float(getattr(symbol, "trade_tick_value_profit", 0.0) or 0.0)
        )

        if tick_value <= 0.0:
            return _risk_rejection(
                "MT5_TICK_VALUE_UNAVAILABLE",
                "MT5 did not provide a positive tick value.",
            )

        daily_loss_percent = _shadow_daily_loss_percent()
        drawdown_percent = (
            _safe_decimal(
                state.get("performance", {}).get("maximum_drawdown_r", 0.0)
            )
            * RISK_PER_TRADE_PERCENT
        )

        engine = RiskEngineV16()
        result = engine.evaluate(
            RiskEvaluationInputV16(
                equity=_safe_decimal(getattr(account, "equity", 0.0)),
                entry_price=_safe_decimal(entry_price),
                stop_loss_price=_safe_decimal(stop_loss_price),
                tick_size=_safe_decimal(tick_size),
                tick_value=_safe_decimal(tick_value),
                volume_min=_safe_decimal(
                    getattr(symbol, "volume_min", 0.01), "0.01"
                ),
                volume_max=_safe_decimal(
                    getattr(symbol, "volume_max", 100.0), "100"
                ),
                volume_step=_safe_decimal(
                    getattr(symbol, "volume_step", 0.01), "0.01"
                ),
                confidence=_safe_decimal(pending.get("confidence")),
                direction=str(pending.get("direction", "")),
                session=str(pending.get("session", "")),
                spread_points=_safe_decimal(effective_spread_points),
                open_positions=0,
                daily_loss_percent=daily_loss_percent,
                drawdown_percent=drawdown_percent,
            )
        )

        payload = result.to_dict()
        payload.update({
            "engine_version": engine.VERSION,
            "integration_version": RISK_INTEGRATION_VERSION,
            "calculation_only": True,
            "order_execution_enabled": False,
            "account_equity": float(getattr(account, "equity", 0.0)),
            "account_currency": getattr(account, "currency", None),
            "symbol": history.symbol,
            "tick_size": tick_size,
            "tick_value": tick_value,
            "volume_min": float(getattr(symbol, "volume_min", 0.0) or 0.0),
            "volume_max": float(getattr(symbol, "volume_max", 0.0) or 0.0),
            "volume_step": float(getattr(symbol, "volume_step", 0.0) or 0.0),
            "daily_loss_percent": float(daily_loss_percent),
            "drawdown_percent": float(drawdown_percent),
            "evaluated_at": _iso(_utc_now()),
        })
        return payload
    except Exception as exc:
        return _risk_rejection(
            "RISK_ENGINE_EVALUATION_ERROR",
            f"{type(exc).__name__}: {exc}",
        )


def _open_pending_trade(
    state: dict[str, Any],
    candle: Candle,
    history: MT5HistoryBatch,
) -> dict[str, Any]:
    pending = state["pending_signal"]
    point = float(history.point)
    observed = float(history.current_spread_points or 0.0)
    effective_spread = max(CONFIGURED_SPREAD_POINTS, observed)
    spread_price = effective_spread * point
    slippage_price = SLIPPAGE_POINTS * point

    raw_entry = float(candle.open)
    actual_entry = raw_entry + spread_price + slippage_price
    atr_value = float(pending["atr"])
    atr_stop = actual_entry - STOP_ATR_MULTIPLIER * atr_value
    swing_stop = float(pending["recent_swing_low"]) - SWING_BUFFER_ATR * atr_value
    candidate = min(atr_stop, swing_stop)
    stop_loss = max(candidate, actual_entry - MAXIMUM_STOP_ATR * atr_value)
    risk_distance = actual_entry - stop_loss
    if risk_distance <= 0.0:
        raise ValueError("Shadow trade risk distance is not positive.")
    take_profit = actual_entry + TAKE_PROFIT_RR * risk_distance

    risk_evaluation = _evaluate_shadow_risk(
        state=state,
        history=history,
        pending=pending,
        entry_price=actual_entry,
        stop_loss_price=stop_loss,
        effective_spread_points=effective_spread,
    )

    trade = {
        "trade_id": str(uuid4()),
        "signal_id": pending["signal_id"],
        "status": "OPEN",
        "direction": "BUY",
        "setup": "DONCHIAN_BREAKOUT",
        "session": pending["session"],
        "confidence": pending["confidence"],
        "signal_at": pending["signal_at"],
        "entry_at": _iso(candle.timestamp),
        "last_processed_candle_at": None,
        "raw_entry_price": raw_entry,
        "entry_price": actual_entry,
        "observed_spread_points": observed,
        "effective_spread_points": effective_spread,
        "slippage_points": SLIPPAGE_POINTS,
        "initial_stop_loss": stop_loss,
        "dynamic_stop_loss": stop_loss,
        "stop_reason": "STOP_LOSS",
        "take_profit": take_profit,
        "risk_distance": risk_distance,
        "atr_at_entry": atr_value,
        "holding_candles": 0,
        "maximum_favorable_excursion_r": 0.0,
        "maximum_adverse_excursion_r": 0.0,
        "commission_r": COMMISSION_R,
        "risk_approved": bool(risk_evaluation.get("approved")),
        "virtual_volume_lots": float(
            risk_evaluation.get("approved_volume") or 0.0
        ),
        "risk_amount": float(
            risk_evaluation.get("estimated_risk_amount") or 0.0
        ),
        "risk_percent": float(
            risk_evaluation.get("estimated_risk_percent") or 0.0
        ),
        "risk_evaluation": risk_evaluation,
    }
    return trade


def _close_trade(
    trade: dict[str, Any],
    candle: Candle,
    raw_exit: float,
    exit_reason: str,
    same_candle_collision: bool,
    point: float,
) -> dict[str, Any]:
    slippage_price = SLIPPAGE_POINTS * point
    actual_exit = raw_exit - slippage_price
    risk_distance = float(trade["risk_distance"])
    raw_entry = float(trade["raw_entry_price"])
    actual_entry = float(trade["entry_price"])
    gross_r = (raw_exit - raw_entry) / risk_distance
    execution_r = (actual_exit - actual_entry) / risk_distance
    execution_cost_r = max(0.0, gross_r - execution_r)
    net_r = execution_r - COMMISSION_R

    return {
        **trade,
        "status": "CLOSED",
        "exit_at": _iso(candle.timestamp),
        "raw_exit_price": raw_exit,
        "exit_price": actual_exit,
        "exit_reason": exit_reason,
        "final_stop_loss": float(trade["dynamic_stop_loss"]),
        "gross_result_r": round(gross_r, 4),
        "execution_cost_r": round(execution_cost_r, 4),
        "total_cost_r": round(execution_cost_r + COMMISSION_R, 4),
        "net_result_r": round(net_r, 4),
        "estimated_pnl": round(
            net_r * float(trade.get("risk_amount", 0.0)),
            2,
        ),
        "account_currency": trade.get(
            "risk_evaluation", {}
        ).get("account_currency"),
        "same_candle_collision": same_candle_collision,
        "closed_recorded_at": _iso(_utc_now()),
    }


def _advance_trade(
    trade: dict[str, Any],
    history: MT5HistoryBatch,
    index: int,
) -> dict[str, Any] | None:
    candle = history.candles[index]
    point = float(history.point)
    entry = float(trade["entry_price"])
    risk = float(trade["risk_distance"])
    dynamic_stop = float(trade["dynamic_stop_loss"])
    take_profit = float(trade["take_profit"])

    trade["holding_candles"] = int(trade["holding_candles"]) + 1
    trade["last_processed_candle_at"] = _iso(candle.timestamp)

    favorable = max(0.0, float(candle.high) - entry) / risk
    adverse = max(0.0, entry - float(candle.low)) / risk
    trade["maximum_favorable_excursion_r"] = round(max(
        float(trade["maximum_favorable_excursion_r"]), favorable
    ), 4)
    trade["maximum_adverse_excursion_r"] = round(max(
        float(trade["maximum_adverse_excursion_r"]), adverse
    ), 4)

    stop_hit = float(candle.low) <= dynamic_stop
    take_hit = float(candle.high) >= take_profit

    if stop_hit and take_hit:
        return _close_trade(
            trade, candle, dynamic_stop, str(trade["stop_reason"]), True, point
        )
    if stop_hit:
        return _close_trade(
            trade, candle, dynamic_stop, str(trade["stop_reason"]), False, point
        )
    if take_hit:
        return _close_trade(
            trade, candle, take_profit, "TAKE_PROFIT", False, point
        )

    # Two closes below EMA20 invalidate a BUY trend. This is evaluated only
    # after the current candle has completed.
    if int(trade["holding_candles"]) >= 3 and index >= 1:
        current_values = [
            item.close for item in history.candles[max(0, index - 80):index + 1]
        ]
        previous_values = current_values[:-1]
        ema_now = _ema(current_values, 20)
        ema_previous = _ema(previous_values, 20)
        previous_candle = history.candles[index - 1]
        if (
            ema_now is not None
            and ema_previous is not None
            and candle.close < ema_now
            and previous_candle.close < ema_previous
        ):
            return _close_trade(
                trade, candle, float(candle.close), "TREND_INVALIDATION", False, point
            )

    # Dynamic stops become active for the following candle, never retroactively.
    mfe = float(trade["maximum_favorable_excursion_r"])
    if mfe >= BREAK_EVEN_TRIGGER_R:
        candidate = entry + BREAK_EVEN_LOCK_R * risk
        if candidate > float(trade["dynamic_stop_loss"]):
            trade["dynamic_stop_loss"] = candidate
            trade["stop_reason"] = "BREAKEVEN_STOP"

    if mfe >= TRAILING_TRIGGER_R:
        recent = history.candles[max(0, index - 80):index + 1]
        atr_value = _atr(recent, 14)
        if atr_value is not None and atr_value > 0.0:
            candidate = float(candle.high) - TRAILING_ATR_MULTIPLIER * atr_value
            candidate = min(candidate, take_profit - 0.05 * risk)
            if candidate > float(trade["dynamic_stop_loss"]):
                trade["dynamic_stop_loss"] = candidate
                trade["stop_reason"] = "TRAILING_STOP"

    if int(trade["holding_candles"]) >= MAX_HOLDING_CANDLES:
        return _close_trade(
            trade, candle, float(candle.close), "TIME_EXIT", False, point
        )

    return None


def _apply_closed_trade(state: dict[str, Any], closed: dict[str, Any]) -> None:
    result = float(closed["net_result_r"])
    state["performance"]["results_r"].append(result)
    if len(state["performance"]["results_r"]) > 1000:
        state["performance"]["results_r"] = state["performance"]["results_r"][-1000:]

    pause = COOLDOWN_AFTER_TRADE
    if result < 0.0:
        state["consecutive_losses"] = int(state["consecutive_losses"]) + 1
        pause += COOLDOWN_AFTER_LOSS
        if int(state["consecutive_losses"]) >= PAUSE_AFTER_CONSECUTIVE_LOSSES:
            pause += LOSS_STREAK_PAUSE_CANDLES
            state["consecutive_losses"] = 0
    else:
        state["consecutive_losses"] = 0

    state["cooldown_remaining_candles"] = pause
    state["counters"]["virtual_trades_closed"] += 1
    update_performance(state)
    append_trade(closed)
    append_event("VIRTUAL_TRADE_CLOSED", {
        "trade_id": closed["trade_id"],
        "exit_at": closed["exit_at"],
        "exit_reason": closed["exit_reason"],
        "net_result_r": closed["net_result_r"],
        "performance": state["performance"],
    })
    print(
        f"[CLOSED] {closed['exit_at']} {closed['exit_reason']} "
        f"NetR={closed['net_result_r']:+.4f}",
        flush=True,
    )


def _process_completed_candle(
    state: dict[str, Any],
    history: MT5HistoryBatch,
    index: int,
) -> None:
    candle = history.candles[index]
    observed_spread = float(history.current_spread_points or 0.0)
    effective_spread = max(CONFIGURED_SPREAD_POINTS, observed_spread)

    state["counters"]["completed_candles_processed"] += 1
    state["market"]["latest_completed_candle_at"] = _iso(candle.timestamp)
    state["market"]["observed_spread_points"] = round(observed_spread, 4)
    state["market"]["effective_spread_points"] = round(effective_spread, 4)

    # Existing virtual trade has priority. A new signal cannot overlap it.
    if state.get("open_trade") is not None:
        closed = _advance_trade(state["open_trade"], history, index)
        if closed is not None:
            state["open_trade"] = None
            _apply_closed_trade(state, closed)
        state["last_analysis"] = {
            "candle_at": _iso(candle.timestamp),
            "status": "MANAGING_OPEN_VIRTUAL_TRADE",
        }
        state["last_processed_candle_at"] = _iso(candle.timestamp)
        return

    # A qualified signal enters at the following candle open, matching the
    # research engine's chronology.
    if state.get("pending_signal") is not None:
        trade = _open_pending_trade(state, candle, history)
        state["pending_signal"] = None

        risk_state = state.setdefault("risk_engine", {
            "integration_version": RISK_INTEGRATION_VERSION,
            "core_version": RiskEngineV16.VERSION,
            "mode": "SHADOW_CALCULATION_ONLY",
            "integrated": True,
            "order_execution_enabled": False,
            "evaluations": 0,
            "approvals": 0,
            "rejections": 0,
            "last_evaluation": None,
        })
        risk_state["evaluations"] = int(
            risk_state.get("evaluations", 0)
        ) + 1
        risk_state["last_evaluation"] = trade["risk_evaluation"]

        if not trade["risk_approved"]:
            risk_state["rejections"] = int(
                risk_state.get("rejections", 0)
            ) + 1
            rejection_codes = trade["risk_evaluation"].get(
                "rejection_codes", []
            )
            append_event("RISK_REJECTED", {
                "signal_id": trade["signal_id"],
                "signal_at": trade["signal_at"],
                "entry_at": trade["entry_at"],
                "rejection_codes": rejection_codes,
                "risk_evaluation": trade["risk_evaluation"],
            })
            state["last_analysis"] = {
                "candle_at": _iso(candle.timestamp),
                "status": "RISK_REJECTED",
                "rejection_codes": rejection_codes,
            }
            state["last_processed_candle_at"] = _iso(candle.timestamp)
            print(
                f"[RISK REJECTED] {trade['entry_at']} "
                f"codes={','.join(rejection_codes)}",
                flush=True,
            )
            return

        risk_state["approvals"] = int(
            risk_state.get("approvals", 0)
        ) + 1
        state["open_trade"] = trade
        state["counters"]["virtual_trades_opened"] += 1

        append_event("RISK_APPROVED", {
            "signal_id": trade["signal_id"],
            "trade_id": trade["trade_id"],
            "approved_volume": trade["virtual_volume_lots"],
            "risk_amount": trade["risk_amount"],
            "risk_percent": trade["risk_percent"],
            "risk_evaluation": trade["risk_evaluation"],
        })
        append_event("VIRTUAL_TRADE_OPENED", {
            "trade_id": trade["trade_id"],
            "signal_at": trade["signal_at"],
            "entry_at": trade["entry_at"],
            "entry_price": trade["entry_price"],
            "stop_loss": trade["initial_stop_loss"],
            "take_profit": trade["take_profit"],
            "effective_spread_points": trade["effective_spread_points"],
            "virtual_volume_lots": trade["virtual_volume_lots"],
            "risk_amount": trade["risk_amount"],
            "risk_percent": trade["risk_percent"],
        })
        print(
            f"[OPEN] {trade['entry_at']} BUY "
            f"entry={trade['entry_price']:.5f} "
            f"SL={trade['initial_stop_loss']:.5f} "
            f"TP={trade['take_profit']:.5f} "
            f"volume={trade['virtual_volume_lots']:.2f} "
            f"risk={trade['risk_percent']:.3f}%",
            flush=True,
        )
        closed = _advance_trade(trade, history, index)
        if closed is not None:
            state["open_trade"] = None
            _apply_closed_trade(state, closed)
        state["last_analysis"] = {
            "candle_at": _iso(candle.timestamp),
            "status": "VIRTUAL_TRADE_ENTERED",
            "risk_approved": True,
            "virtual_volume_lots": trade["virtual_volume_lots"],
            "risk_percent": trade["risk_percent"],
        }
        state["last_processed_candle_at"] = _iso(candle.timestamp)
        return

    # Cooldown consumes complete candles and prevents immediate re-entry.
    remaining = int(state.get("cooldown_remaining_candles", 0))
    if remaining > 0:
        state["cooldown_remaining_candles"] = remaining - 1
        state["last_analysis"] = {
            "candle_at": _iso(candle.timestamp),
            "status": "COOLDOWN",
            "remaining_candles": remaining - 1,
        }
        state["last_processed_candle_at"] = _iso(candle.timestamp)
        return

    signal = _analyze_at(history, index, effective_spread)
    session = _session_name(signal.latest_candle_at)
    direction_allowed = signal.decision == "BUY"
    session_allowed = session in ALLOWED_SESSIONS
    qualified = bool(
        signal.threshold_passed
        and direction_allowed
        and session_allowed
    )

    analysis = {
        "candle_at": _iso(candle.timestamp),
        "decision": signal.decision,
        "candidate_direction": signal.candidate_direction,
        "confidence": round(float(signal.confidence), 2),
        "threshold_passed": bool(signal.threshold_passed),
        "session": session,
        "session_allowed": session_allowed,
        "direction_allowed": direction_allowed,
        "qualified_for_shadow_entry": qualified,
        "market_regime": signal.market_regime,
        "h1_trend": signal.h1_trend,
        "h4_trend": signal.h4_trend,
        "primary_trend": signal.primary_trend,
        "spread_filter_passed": signal.spread_filter_passed,
        "spread_atr_ratio": round(float(signal.spread_atr_ratio), 6),
        "reasons": list(signal.reasons),
        "rejection_codes": list(signal.rejection_codes),
    }
    state["last_analysis"] = analysis
    state["counters"]["analyses"] += 1
    append_event("ANALYSIS", analysis)

    if qualified:
        pending = _pending_from_signal(signal, session)
        state["pending_signal"] = pending
        state["counters"]["qualified_signals"] += 1
        append_event("SIGNAL_QUALIFIED", pending)
        print(
            f"[SIGNAL] {pending['signal_at']} BUY "
            f"confidence={pending['confidence']:.2f}% session={session}",
            flush=True,
        )

    state["last_processed_candle_at"] = _iso(candle.timestamp)


class ShadowModeRunner:
    def __init__(self, poll_seconds: int = 20) -> None:
        if poll_seconds < 5 or poll_seconds > 300:
            raise ValueError("poll_seconds must be between 5 and 300.")
        self.poll_seconds = poll_seconds
        self.paths = shadow_paths()
        self._lock_owned = False

    def _acquire_lock(self) -> None:
        if self.paths["lock"].exists():
            state = load_state()
            heartbeat = _parse_iso(state.get("heartbeat_at"))
            if heartbeat is not None:
                age = (_utc_now() - heartbeat).total_seconds()
                if age < max(120, self.poll_seconds * 4):
                    raise RuntimeError(
                        "Another Shadow Mode runner appears active. Stop it before starting another one."
                    )
            self.paths["lock"].unlink(missing_ok=True)
        self.paths["lock"].write_text(str(os.getpid()), encoding="utf-8")
        self._lock_owned = True

    def _release_lock(self) -> None:
        if self._lock_owned:
            self.paths["lock"].unlink(missing_ok=True)
            self._lock_owned = False

    def _mark_started(self) -> dict[str, Any]:
        state = load_state()
        now = _iso(_utc_now())
        state.update({
            "runner_status": "RUNNING",
            "process_id": os.getpid(),
            "started_at": now,
            "stopped_at": None,
            "heartbeat_at": now,
            "poll_seconds": self.poll_seconds,
            "last_error": None,
        })
        save_state(state)
        append_event("RUNNER_STARTED", {
            "process_id": os.getpid(),
            "poll_seconds": self.poll_seconds,
            "mode": state["mode"],
        })
        return state

    def _mark_stopped(self, reason: str) -> None:
        state = load_state()
        now = _iso(_utc_now())
        state.update({
            "runner_status": "STOPPED",
            "process_id": None,
            "stopped_at": now,
            "heartbeat_at": now,
        })
        save_state(state)
        append_event("RUNNER_STOPPED", {"reason": reason})

    def poll_once(self) -> int:
        state = load_state()
        history = read_historical_candles(
            symbol=SYMBOL,
            timeframe=TIMEFRAME,
            count=HISTORY_COUNT,
        )
        state["market"].update({
            "server": history.server,
            "resolved_symbol": history.symbol,
            "point": history.point,
            "digits": history.digits,
            "timestamp_mode": history.timestamp_mode,
            "server_timezone": history.server_timezone,
            "detected_offset_hours": history.detected_offset_hours,
            "latest_completed_candle_at": _iso(history.last_candle_at),
        })

        last_processed = _parse_iso(state.get("last_processed_candle_at"))
        if last_processed is None:
            new_indices = [len(history.candles) - 1]
        else:
            new_indices = [
                index
                for index, candle in enumerate(history.candles)
                if candle.timestamp > last_processed
            ]

        for index in new_indices:
            _process_completed_candle(state, history, index)

        state.update({
            "runner_status": "RUNNING",
            "process_id": os.getpid(),
            "heartbeat_at": _iso(_utc_now()),
            "poll_seconds": self.poll_seconds,
            "last_error": None,
        })
        save_state(state)
        return len(new_indices)

    def run_forever(self) -> None:
        self._acquire_lock()
        self._mark_started()
        print("ForexAI Shadow + Risk Mode V1.7 started.", flush=True)
        print("EURUSD M15 | BUY only | London + Overlap", flush=True)
        print("Risk sizing: 0.50% calculation-only | Broker execution disabled.", flush=True)
        print("Press Ctrl+C to stop safely.", flush=True)
        try:
            while True:
                try:
                    processed = self.poll_once()
                    if processed:
                        state = load_state()
                        print(
                            f"[HEARTBEAT] processed={processed} "
                            f"last={state['last_processed_candle_at']} "
                            f"open={state['open_trade'] is not None} "
                            f"closed={state['performance']['trades']}",
                            flush=True,
                        )
                except Exception as exc:  # Runner must remain alive after transient MT5 errors.
                    state = load_state()
                    state["last_error"] = {
                        "at": _iso(_utc_now()),
                        "message": str(exc),
                        "type": type(exc).__name__,
                    }
                    state["heartbeat_at"] = _iso(_utc_now())
                    save_state(state)
                    append_event("ERROR", state["last_error"])
                    print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
                time.sleep(self.poll_seconds)
        except KeyboardInterrupt:
            self._mark_stopped("USER_STOPPED")
            print("Shadow Mode stopped safely.", flush=True)
        finally:
            self._release_lock()
