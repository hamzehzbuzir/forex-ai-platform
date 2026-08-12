"""
AI Trading Engine — modular AI/ML trading brain for a Forex platform.

Intended integration pattern with your existing platform/MT5 infra:

    from ai_trading_engine.orchestrator.decision_engine import DecisionEngine
    from ai_trading_engine.risk.risk_manager import RiskManager, RiskConfig, AccountState
    from ai_trading_engine.market_condition.regime_classifier import RegimeClassifier
    from ai_trading_engine.strategies import build_default_strategies
    from ai_trading_engine.database.trade_store import TradeStore, TradeRecord

    engine = DecisionEngine(
        strategies=build_default_strategies(),
        regime_classifier=RegimeClassifier(),
        risk_manager=RiskManager(RiskConfig(account_balance=your_equity)),
        confidence_model=None,      # None until you've trained + promoted one
        strategy_selector=None,
    )

    decision = engine.decide(df=your_ohlc_dataframe, symbol="EURUSD",
                              account=your_account_state,
                              current_spread=your_current_spread,
                              pip_value_per_unit=your_pip_value)

    if decision.take_trade:
        # hand decision.signal / decision.risk_decision to YOUR execution
        # layer (MT5 order send etc). This engine never talks to a broker.
        ...

See README.md for the full architecture and the learning-loop workflow.
"""

__version__ = "1.1.0"
