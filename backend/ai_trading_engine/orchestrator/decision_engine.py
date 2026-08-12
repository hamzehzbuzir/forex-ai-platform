"""Live AI decision orchestrator.

The engine is deliberately broker-agnostic: it returns a structured decision
and never sends an order itself. The caller's MT5 execution layer remains the
only component allowed to place trades.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
import pandas as pd

from ai_trading_engine.config import EngineConfig
from ai_trading_engine.strategies.base import Strategy, Signal
from ai_trading_engine.market_condition.regime_classifier import RegimeClassifier, RegimeSnapshot
from ai_trading_engine.risk.risk_manager import RiskManager, AccountState, RiskDecision, SymbolSpec
from ai_trading_engine.ml.confidence_model import TrainedConfidenceModel
from ai_trading_engine.ml.strategy_selector import StrategySelector
from ai_trading_engine.analysis.feature_engineering import build_live_feature_row
from ai_trading_engine.indicators.technical import support_resistance_levels


@dataclass
class ExecutionDecision:
    take_trade: bool
    reason: str
    signal: Optional[Signal] = None
    regime: Optional[RegimeSnapshot] = None
    ai_confidence: float = 0.0
    risk_decision: Optional[RiskDecision] = None
    trade_context: dict = field(default_factory=dict)


class DecisionEngine:
    def __init__(
        self,
        strategies: list[Strategy],
        regime_classifier: RegimeClassifier,
        risk_manager: RiskManager,
        confidence_model: Optional[TrainedConfidenceModel] = None,
        strategy_selector: Optional[StrategySelector] = None,
        min_confidence_to_trade: float = 0.70,
        model_version: Optional[str] = None,
        allow_rule_based_cold_start: bool = False,
    ):
        if not 0.0 <= min_confidence_to_trade <= 1.0:
            raise ValueError("min_confidence_to_trade must be between 0 and 1")
        self.strategies = strategies
        self.regime_classifier = regime_classifier
        self.risk_manager = risk_manager
        self.confidence_model = confidence_model
        self.strategy_selector = strategy_selector or StrategySelector()
        self.min_confidence_to_trade = min_confidence_to_trade
        self.allow_rule_based_cold_start = allow_rule_based_cold_start
        self.model_version = model_version or (
            confidence_model.version_id if confidence_model else EngineConfig.model_version_fallback
        )

    def decide(
        self,
        df: pd.DataFrame,
        symbol: str,
        account: AccountState,
        current_spread: float,
        pip_value_per_unit: float | None = None,
        symbol_spec: SymbolSpec | None = None,
        user_id: str | None = None,
        account_id: str | None = None,
        timeframe: str | None = None,
        broker_server: str | None = None,
    ) -> ExecutionDecision:
        self._validate_market_data(df)
        regime = self.regime_classifier.classify(df)

        eligible = [s for s in self.strategies if regime.regime in s.suitable_regimes]
        if not eligible:
            return ExecutionDecision(False, f"No strategy eligible for current regime '{regime.regime}'", regime=regime)

        candidates: list[tuple[Strategy, Signal]] = []
        strategy_errors: list[str] = []
        for strat in eligible:
            try:
                sig = strat.generate_signal(df, symbol)
            except Exception as exc:  # isolate a broken strategy from the engine
                strategy_errors.append(f"{strat.name}: {type(exc).__name__}")
                continue
            if sig is not None:
                candidates.append((strat, sig))

        if not candidates:
            suffix = f"; isolated errors: {', '.join(strategy_errors)}" if strategy_errors else ""
            return ExecutionDecision(False, "No strategy produced a valid setup on this bar" + suffix, regime=regime)

        ranked = self.strategy_selector.rank_signals(candidates, regime.regime)
        best_strategy, best_signal = ranked[0]

        # Production safety: no ML model means no live AI trade unless explicitly
        # enabled for controlled demo/cold-start collection.
        if self.confidence_model is None and not self.allow_rule_based_cold_start:
            return ExecutionDecision(
                False,
                "No promoted confidence model is loaded; cold-start trading is disabled",
                signal=best_signal,
                regime=regime,
            )

        now = pd.Timestamp(df.index[-1])
        ai_confidence = self._score_confidence(
            best_strategy, best_signal, regime, current_spread=current_spread, timestamp=now
        )

        context = self._build_trade_context(
            best_strategy, best_signal, regime, df, symbol, ai_confidence, current_spread,
            user_id=user_id, account_id=account_id, timeframe=timeframe, broker_server=broker_server,
        )

        if ai_confidence < self.min_confidence_to_trade:
            return ExecutionDecision(
                False,
                f"AI confidence {ai_confidence:.2f} below threshold {self.min_confidence_to_trade:.2f}",
                signal=best_signal, regime=regime, ai_confidence=ai_confidence, trade_context=context,
            )

        risk_decision = self.risk_manager.evaluate(
            best_signal,
            symbol,
            account,
            ai_confidence,
            current_spread,
            pip_value_per_unit=pip_value_per_unit,
            symbol_spec=symbol_spec,
        )

        if not risk_decision.approved:
            return ExecutionDecision(
                False,
                f"Rejected by risk manager: {risk_decision.reason}",
                signal=best_signal, regime=regime, ai_confidence=ai_confidence,
                risk_decision=risk_decision, trade_context=context,
            )

        return ExecutionDecision(
            True, "Approved", signal=best_signal, regime=regime,
            ai_confidence=ai_confidence, risk_decision=risk_decision, trade_context=context,
        )

    @staticmethod
    def _validate_market_data(df: pd.DataFrame) -> None:
        required = {"open", "high", "low", "close"}
        if df is None or len(df) == 0:
            raise ValueError("OHLC dataframe is empty")
        missing = required.difference(df.columns)
        if missing:
            raise ValueError(f"OHLC dataframe missing columns: {sorted(missing)}")
        if not isinstance(df.index, pd.DatetimeIndex):
            raise ValueError("OHLC dataframe index must be a DatetimeIndex")
        if df.index.tz is None:
            raise ValueError("OHLC dataframe DatetimeIndex must be timezone-aware (UTC recommended)")

    def _score_confidence(
        self,
        strategy: Strategy,
        signal: Signal,
        regime: RegimeSnapshot,
        current_spread: float,
        timestamp: pd.Timestamp,
    ) -> float:
        if self.confidence_model is None:
            selector_score = self.strategy_selector.score(strategy.name, regime.regime)
            return round(0.5 * signal.raw_score + 0.5 * selector_score, 4)

        row = self._signal_to_feature_row(
            strategy, signal, regime, current_spread=current_spread, timestamp=timestamp
        )
        model_conf = self.confidence_model.predict_confidence(row)
        # The model carries most of the weight; strategy raw score remains a
        # bounded secondary sanity signal rather than overriding learned data.
        return round(0.8 * model_conf + 0.2 * signal.raw_score, 4)

    def _signal_to_feature_row(
        self,
        strategy: Strategy,
        signal: Signal,
        regime: RegimeSnapshot,
        current_spread: float,
        timestamp: pd.Timestamp,
    ) -> pd.DataFrame:
        context = {
            "strategy": strategy.name,
            "direction": signal.direction.value,
            "market_regime": regime.regime,
            "trend_direction": regime.trend_direction,
            "session": regime.session,
            "day_of_week": timestamp.day_name(),
            "risk_reward": signal.risk_reward,
            "ai_confidence": signal.raw_score,
            "adx": regime.adx,
            "atr": signal.meta.get("atr", 0.0),
            "atr_percentile": regime.atr_percentile,
            "hour_of_day": timestamp.hour,
            "spread": current_spread,
            "indicators": signal.meta,
        }
        return build_live_feature_row(context)

    def _build_trade_context(
        self,
        strategy: Strategy,
        signal: Signal,
        regime: RegimeSnapshot,
        df: pd.DataFrame,
        symbol: str,
        ai_confidence: float,
        spread: float,
        user_id: str | None,
        account_id: str | None,
        timeframe: str | None,
        broker_server: str | None,
    ) -> dict:
        now = pd.Timestamp(df.index[-1])
        structure = support_resistance_levels(df)
        return {
            "user_id": user_id,
            "account_id": account_id,
            "model_version": self.model_version,
            "strategy_version": getattr(strategy, "version", "1"),
            "timeframe": timeframe,
            "broker_server": broker_server,
            "symbol": symbol,
            "strategy": strategy.name,
            "direction": signal.direction.value,
            "entry_time": str(now),
            "entry_price": signal.entry_price,
            "stop_loss": signal.stop_loss,
            "take_profit": signal.take_profit,
            "risk_reward": signal.risk_reward,
            "ai_confidence": ai_confidence,
            "setup_reason": signal.setup_reason,
            "market_regime": regime.regime,
            "trend_direction": regime.trend_direction,
            "adx": regime.adx,
            "atr": signal.meta.get("atr", 0.0),
            "atr_percentile": regime.atr_percentile,
            "session": regime.session,
            "day_of_week": now.day_name(),
            "hour_of_day": now.hour,
            "spread": spread,
            "indicators": signal.meta,
            "market_structure": structure,
        }
