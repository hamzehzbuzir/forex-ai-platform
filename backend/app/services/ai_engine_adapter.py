from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from ai_trading_engine.market_condition.regime_classifier import (
    RegimeClassifier,
)
from ai_trading_engine.strategies import STRATEGY_REGISTRY
from ai_trading_engine.strategies.base import Strategy


@dataclass(frozen=True, slots=True)
class AIEngineV11Analysis:
    engine_version: str
    strategy: str
    symbol: str

    market_regime: str
    trend_direction: str
    session: str

    signal_available: bool

    direction: str | None = None
    strategy_raw_score: float | None = None

    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_reward: float | None = None

    setup_reason: str | None = None

    indicators: dict[str, Any] | None = None

    ml_model_loaded: bool = False
    model_confidence: float | None = None
    final_confidence: float | None = None

    allowed_to_trade: bool = False
    mode: str = "ANALYSIS_ONLY"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AIEngineAdapter:
    """
    Safe boundary between Forex AI Platform and AI Engine V1.1.

    Current integration stage:
    - REAL market candles are allowed.
    - Trader manually selects the strategy.
    - Market regime detection is active.
    - Strategy signal generation is active.
    - No ML model is claimed to be loaded yet.
    - No order execution exists here.
    - No database mutation exists here.
    """

    ENGINE_VERSION = "1.1.0"

    def __init__(self) -> None:
        self._regime_classifier = RegimeClassifier()

    @staticmethod
    def available_strategies() -> list[str]:
        return sorted(STRATEGY_REGISTRY.keys())

    @staticmethod
    def _build_selected_strategy(
        strategy_name: str,
        strategy_kwargs: dict[str, Any] | None = None,
    ) -> Strategy:
        normalized = strategy_name.strip()

        strategy_class = STRATEGY_REGISTRY.get(
            normalized
        )

        if strategy_class is None:
            available = ", ".join(
                sorted(STRATEGY_REGISTRY.keys())
            )

            raise ValueError(
                f"Unknown strategy '{strategy_name}'. "
                f"Available strategies: {available}"
            )

        # Some strategies need live inputs that are not candles.
        # carry_trade picks its direction from the broker's swap
        # rates; built bare it falls back to a static table with no
        # AUDJPY entry, so it could never fire on the one symbol it
        # is validated on. The caller supplies those inputs here.
        return strategy_class(
            **(strategy_kwargs or {})
        )

    @staticmethod
    def candles_to_dataframe(
        candles: list[object],
    ) -> pd.DataFrame:
        if not candles:
            raise ValueError(
                "No market candles were provided."
            )

        rows: list[dict[str, Any]] = []

        for candle in candles:
            timestamp = getattr(
                candle,
                "timestamp",
                None,
            )

            if timestamp is None:
                raise ValueError(
                    "Every candle requires a timestamp."
                )

            rows.append(
                {
                    "timestamp": timestamp,
                    "open": float(
                        candle.open
                    ),
                    "high": float(
                        candle.high
                    ),
                    "low": float(
                        candle.low
                    ),
                    "close": float(
                        candle.close
                    ),
                    "volume": float(
                        getattr(
                            candle,
                            "volume",
                            0.0,
                        )
                    ),
                }
            )

        frame = pd.DataFrame(rows)

        frame["timestamp"] = pd.to_datetime(
            frame["timestamp"],
            utc=True,
        )

        frame = (
            frame
            .sort_values("timestamp")
            .drop_duplicates(
                subset=["timestamp"],
                keep="last",
            )
            .set_index("timestamp")
        )

        if not isinstance(
            frame.index,
            pd.DatetimeIndex,
        ):
            raise ValueError(
                "Market timestamps must create "
                "a DatetimeIndex."
            )

        if frame.index.tz is None:
            raise ValueError(
                "Market timestamps must be "
                "timezone-aware."
            )

        return frame

    def analyze_selected_strategy(
        self,
        *,
        candles: list[object],
        symbol: str,
        strategy_name: str,
        context_candles: dict[str, list[object]] | None = None,
        strategy_kwargs: dict[str, Any] | None = None,
    ) -> AIEngineV11Analysis:
        frame = self.candles_to_dataframe(
            candles
        )

        strategy = self._build_selected_strategy(
            strategy_name,
            strategy_kwargs,
        )

        minimum_bars = max(
            strategy.min_bars_required,
            self._regime_classifier.lookback,
        )

        if len(frame) < minimum_bars:
            raise ValueError(
                f"Strategy '{strategy.name}' requires "
                f"at least {minimum_bars} candles; "
                f"received {len(frame)}."
            )

        regime = self._regime_classifier.classify(
            frame
        )

        if (
            regime.regime
            not in strategy.suitable_regimes
        ):
            return AIEngineV11Analysis(
                engine_version=self.ENGINE_VERSION,
                strategy=strategy.name,
                symbol=symbol,
                market_regime=regime.regime,
                trend_direction=(
                    regime.trend_direction
                ),
                session=regime.session,
                signal_available=False,
                setup_reason=(
                    "The trader-selected strategy "
                    "is not suitable for the "
                    f"current '{regime.regime}' "
                    "market regime."
                ),
            )

        context_frames: dict[str, pd.DataFrame] = {}

        if context_candles:
            for context_timeframe, items in context_candles.items():
                if not items:
                    continue

                context_frames[context_timeframe] = (
                    self.candles_to_dataframe(items)
                )

        contextual_generator = getattr(
            strategy,
            "generate_signal_with_context",
            None,
        )

        if (
            callable(contextual_generator)
            and context_frames
        ):
            signal = contextual_generator(
                frame,
                symbol,
                context_candles=context_frames,
            )
        else:
            signal = strategy.generate_signal(
                frame,
                symbol,
            )

        if signal is None:
            return AIEngineV11Analysis(
                engine_version=self.ENGINE_VERSION,
                strategy=strategy.name,
                symbol=symbol,
                market_regime=regime.regime,
                trend_direction=(
                    regime.trend_direction
                ),
                session=regime.session,
                signal_available=False,
                setup_reason=(
                    "The selected strategy found "
                    "no valid setup on the "
                    "latest closed candle."
                ),
            )

        return AIEngineV11Analysis(
            engine_version=self.ENGINE_VERSION,
            strategy=strategy.name,
            symbol=symbol,
            market_regime=regime.regime,
            trend_direction=(
                regime.trend_direction
            ),
            session=regime.session,
            signal_available=True,
            direction=signal.direction.value,
            strategy_raw_score=round(
                float(signal.raw_score),
                4,
            ),
            entry_price=float(
                signal.entry_price
            ),
            stop_loss=float(
                signal.stop_loss
            ),
            take_profit=float(
                signal.take_profit
            ),
            risk_reward=float(
                signal.risk_reward
            ),
            setup_reason=signal.setup_reason,
            indicators=dict(signal.meta),
        )


def evaluate_demo_cold_start_preflight(
    *,
    candles: list[object],
    symbol: str,
    strategy_name: str,
    equity: float,
    open_positions: list[dict[str, object]],
    spread_price: float,
    tick_size: float,
    tick_value_per_lot: float,
    contract_size: float,
    volume_min: float,
    volume_max: float,
    volume_step: float,
    user_id: str,
    account_id: str,
    timeframe: str,
    broker_server: str,
) -> dict[str, Any]:
    """
    Controlled DEMO pre-flight.

    IMPORTANT:
    - No trained ML model is loaded here.
    - Confidence is rule-based cold-start confidence.
    - No database write occurs.
    - No MT5 order occurs.
    """

    from ai_trading_engine.ml.strategy_selector import (
        StrategySelector,
    )
    from ai_trading_engine.orchestrator.decision_engine import (
        DecisionEngine,
    )
    from ai_trading_engine.risk.risk_manager import (
        AccountState,
        RiskConfig,
        RiskManager,
        SymbolSpec,
    )

    adapter = AIEngineAdapter()

    frame = adapter.candles_to_dataframe(
        candles
    )

    strategy = adapter._build_selected_strategy(
        strategy_name
    )

    # --------------------------------------------------------
    # Conservative DEMO test risk
    # --------------------------------------------------------

    risk_config = RiskConfig(
        account_balance=float(equity),

        # Base risk before confidence adjustment.
        risk_per_trade_pct=0.25,

        # Absolute hard cap.
        max_risk_per_trade_pct=0.25,

        max_daily_loss_pct=3.0,
        max_weekly_loss_pct=6.0,

        # For first DEMO execution test:
        # if ANY position already exists, reject another one.
        max_open_positions=1,

        max_positions_per_symbol=1,

        max_correlated_exposure_pct=0.50,

        max_spread_pct_of_stop=0.15,

        min_risk_reward=1.50,
    )

    risk_manager = RiskManager(
        risk_config
    )

    # No historical trades yet.
    # Neutral Bayesian prior = 50%.
    selector = StrategySelector(
        prior_win_rate=0.50,
        prior_strength=20,
    )

    engine = DecisionEngine(
        # ONLY the trader-selected strategy.
        strategies=[strategy],

        regime_classifier=(
            adapter._regime_classifier
        ),

        risk_manager=risk_manager,

        # No trained ML model yet.
        confidence_model=None,

        strategy_selector=selector,

        # Our required confidence gate.
        min_confidence_to_trade=0.70,

        model_version=(
            "rule_based_demo_cold_start_v1"
        ),

        # DEMO data collection only.
        allow_rule_based_cold_start=True,
    )

    account_state = AccountState(
        equity=float(equity),

        # These will later be replaced by
        # persisted daily/weekly performance.
        daily_pnl_pct=0.0,
        weekly_pnl_pct=0.0,

        open_positions=open_positions,
    )

    symbol_spec = SymbolSpec(
        tick_size=float(tick_size),

        tick_value_per_lot=float(
            tick_value_per_lot
        ),

        contract_size=float(
            contract_size
        ),

        volume_min=float(
            volume_min
        ),

        volume_max=float(
            volume_max
        ),

        volume_step=float(
            volume_step
        ),
    )

    decision = engine.decide(
        frame,
        symbol,
        account_state,

        # IMPORTANT:
        # Risk engine expects spread in PRICE units.
        current_spread=float(
            spread_price
        ),

        symbol_spec=symbol_spec,

        user_id=user_id,
        account_id=account_id,
        timeframe=timeframe,
        broker_server=broker_server,
    )

    signal = decision.signal
    risk = decision.risk_decision

    final_confidence = float(
        decision.ai_confidence
    )

    threshold_passed = (
        final_confidence >= 0.70
    )

    risk_approved = (
        bool(risk.approved)
        if risk is not None
        else False
    )

    eligible = bool(
        decision.take_trade
        and threshold_passed
        and risk_approved
    )

    return {
        "confidence_type": (
            "RULE_BASED_DEMO_COLD_START"
        ),

        "ml_model_loaded": False,

        "model_version": (
            "rule_based_demo_cold_start_v1"
        ),

        "minimum_confidence": 0.70,

        "final_confidence": (
            final_confidence
        ),

        "threshold_passed": (
            threshold_passed
        ),

        "take_trade": bool(
            decision.take_trade
        ),

        "eligible_for_demo_execution": (
            eligible
        ),

        "decision_reason": (
            decision.reason
        ),

        "strategy": (
            signal.strategy_name
            if signal is not None
            else strategy.name
        ),

        "direction": (
            signal.direction.value
            if signal is not None
            else None
        ),

        "strategy_raw_score": (
            float(signal.raw_score)
            if signal is not None
            else None
        ),

        "entry_price": (
            float(signal.entry_price)
            if signal is not None
            else None
        ),

        "stop_loss": (
            float(signal.stop_loss)
            if signal is not None
            else None
        ),

        "take_profit": (
            float(signal.take_profit)
            if signal is not None
            else None
        ),

        "risk_reward": (
            float(signal.risk_reward)
            if signal is not None
            else None
        ),

        "market_regime": (
            decision.regime.regime
            if decision.regime is not None
            else None
        ),

        "trend_direction": (
            decision.regime.trend_direction
            if decision.regime is not None
            else None
        ),

        "session": (
            decision.regime.session
            if decision.regime is not None
            else None
        ),

        "risk_approved": (
            risk_approved
        ),

        "risk_reason": (
            risk.reason
            if risk is not None
            else None
        ),

        "risk_pct": (
            float(risk.risk_pct)
            if risk is not None
            else 0.0
        ),

        "risk_amount": (
            float(risk.risk_amount)
            if risk is not None
            else 0.0
        ),

        "position_size_lots": (
            float(risk.position_size_lots)
            if risk is not None
            else 0.0
        ),

        "position_size_units": (
            float(risk.position_size_units)
            if risk is not None
            else 0.0
        ),

        "trade_context": (
            decision.trade_context
        ),

        # Execution remains hard-disabled here.
        "execution_enabled": False,
        "order_check_performed": False,
        "order_sent": False,
        "mode": "DEMO_PREFLIGHT_ONLY",

        # Important current limitation.
        "daily_weekly_loss_gate_source": (
            "PLACEHOLDER_ZERO_UNTIL_HISTORY_GATE"
        ),
    }
