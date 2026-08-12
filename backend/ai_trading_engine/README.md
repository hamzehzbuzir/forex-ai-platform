# AI Trading Engine — Forex AI/ML Brain

A modular AI/ML decision-making core designed to plug into your existing
Forex platform + MT5 execution layer. This package makes **no assumptions
about your broker, execution, or UI** — it takes OHLC data in and returns
structured trading decisions out. Your platform handles order placement,
data feeds, and MT5 connectivity.

## Architecture

```
ai_trading_engine/
├── indicators/         Pure technical-indicator functions (EMA, RSI, MACD,
│                        ATR, Bollinger Bands, ADX, Stochastic, swing
│                        highs/lows, support/resistance clustering, session)
│
├── strategies/          Five independent, modular strategies. Each is a
│                        pure function (data in -> Signal out), individually
│                        backtestable, with a declared `suitable_regimes`.
│   ├── trend_following.py       EMA cross + ADX filter (trending markets)
│   ├── mean_reversion.py        RSI + Bollinger Bands (ranging markets)
│   ├── breakout.py              Volatility squeeze breakout
│   ├── momentum.py              MACD histogram acceleration + ROC
│   └── support_resistance.py    Price-action rejection at S/R levels
│   Add a new strategy by subclassing `Strategy` and registering it in
│   `strategies/__init__.py` — nothing else needs to change.
│
├── market_condition/     RegimeClassifier: rule-based, explainable
│                        classification into trending / ranging / volatile /
│                        quiet. This is the hard filter that decides which
│                        strategies are even asked for a signal.
│
├── risk/               RiskManager: position sizing, per-trade / daily /
│                        weekly loss limits, correlated-pair exposure caps,
│                        spread sanity checks, min risk/reward enforcement.
│                        This is the final, non-negotiable gate before any
│                        signal becomes an order.
│
├── backtest/
│   ├── engine.py         Bar-by-bar, no-lookahead backtesting engine
│   ├── metrics.py         Win rate, profit factor, Sharpe/Sortino/Calmar,
│                         expectancy, drawdown, and a *consistency score*
│                         (fraction of time sub-periods that were profitable)
│   └── walk_forward.py     Rolling train/out-of-sample windows. A strategy
│                         must pass out-of-sample in most windows AND show
│                         limited in-sample -> out-of-sample performance
│                         decay, or it's flagged as overfit and rejected.
│
├── database/
│   └── trade_store.py     SQLite trade-learning database. Every trade
│                         (backtest/demo/live) is logged with full context:
│                         pair, strategy, direction, entry/SL/TP/exit, P&L,
│                         R:R, AI confidence, regime, trend, session, day/
│                         time, spread, indicator snapshot, market structure,
│                         and post-trade analysis. Also tracks model_versions
│                         and which one is currently promoted to live.
│
├── analysis/
│   ├── post_trade_analyzer.py  Rule-based diagnostic that runs on every
│   │                          closed trade: was entry early/late, was the
│   │                          strategy suited to the regime, was the stop
│   │                          too tight/loose, was the target realistic,
│   │                          was volatility unusual, did session matter —
│   │                          producing a structured, human-readable
│   │                          explanation plus MAE/MFE metrics.
│   └── feature_engineering.py   Turns the trade database into an ML-ready
│                              feature matrix, using ONLY information that
│                              was known at entry time (no leakage from
│                              exit price / P&L / post-trade fields).
│
├── ml/
│   ├── confidence_model.py    Gradient-boosted classifier predicting
│   │                         P(win) for a candidate setup. Validated with
│   │                         TimeSeriesSplit (chronological, never shuffled)
│   │                         cross-validation — reports honest out-of-fold
│   │                         AUC/Brier score, not training-set fit.
│   ├── strategy_selector.py    Learns a Bayesian-smoothed (strategy, regime)
│   │                         win-rate/expectancy score from trade history,
│   │                         used to rank candidates when multiple
│   │                         strategies fire, or down-weight an eligible
│   │                         strategy that's been empirically underperforming.
│   ├── trainer.py            Decides WHEN retraining is even attempted
│   │                         (minimum new trades AND minimum elapsed time —
│   │                         this is what prevents the system from
│   │                         "automatically changing the live strategy
│   │                         after every individual trade"). Produces a
│   │                         CANDIDATE model; never touches production.
│   └── promotion_gate.py       The single choke point a candidate model
│                              must pass to go live: backtest thresholds ->
│                              walk-forward/OOS validation -> demo-trading
│                              evidence (min trades AND min elapsed days) ->
│                              performance comparison against the current
│                              production model. All stages must pass, with
│                              itemized reasons on any failure. Only on
│                              approval does it call `promote_model_version`.
│
├── orchestrator/
│   └── decision_engine.py    The live entry point: classify regime -> ask
│                             only eligible strategies -> rank multi-signal
│                             ties by learned score -> score confidence ->
│                             filter below threshold -> pass to RiskManager
│                             -> return a fully-specified ExecutionDecision
│                             for YOUR execution layer to act on.
│
└── tests/test_end_to_end.py   Runs the full pipeline on synthetic data:
                              backtest all 5 strategies, walk-forward
                              validate, log trades + post-trade analysis to
                              a real SQLite DB, train the confidence model,
                              run demo trades through the promotion gate.
```

## The learning loop, end to end

```
 New trade closes
        │
        ▼
 post_trade_analyzer.analyze_trade()      (rule-based, immediate)
        │
        ▼
 TradeStore.insert_trade() / update_post_trade_analysis()
        │
        ▼
 (accumulates over many trades — no live behaviour changes yet)
        │
        ▼
 TrainingOrchestrator.should_retrain()    (gated: min new trades AND
        │                                  min days elapsed)
        ▼
 TrainingOrchestrator.run_training_cycle()  -> CANDIDATE model only
        │
        ▼
 backtest all strategies on latest data (backtest/engine.py + metrics.py)
        │
        ▼
 walk_forward_validate()  -> reject if out-of-sample fails or decay is high
        │
        ▼
 candidate runs as `source='demo'` in your platform for N days / M trades
        │
        ▼
 PromotionGate.evaluate()  -> checks backtest + walk-forward + demo evidence
        │                     + comparison against current production model
        ▼
   PASS  ──────────────────────────────────────►  promote_model_version()
   FAIL  ──► itemized reasons, stays on current production model
```

No stage is skipped, and nothing is promoted based on a single trade or a
single lucky backtest window — that's enforced structurally, not just by
convention.

## Integration with your existing platform

```python
from ai_trading_engine.orchestrator.decision_engine import DecisionEngine
from ai_trading_engine.risk.risk_manager import RiskManager, RiskConfig, AccountState
from ai_trading_engine.market_condition.regime_classifier import RegimeClassifier
from ai_trading_engine.strategies import build_default_strategies
from ai_trading_engine.database.trade_store import TradeStore, TradeRecord
from ai_trading_engine.analysis.post_trade_analyzer import analyze_trade

store = TradeStore(db_path="trading_engine.db")

engine = DecisionEngine(
    strategies=build_default_strategies(),
    regime_classifier=RegimeClassifier(),
    risk_manager=RiskManager(RiskConfig(account_balance=your_equity)),
    confidence_model=None,   # load a promoted model once you have one
    strategy_selector=None,  # or a fitted StrategySelector
)

decision = engine.decide(
    df=your_ohlc_dataframe,        # from your MT5 data feed
    symbol="EURUSD",
    account=AccountState(equity=your_equity, open_positions=[...]),
    current_spread=your_live_spread,
    pip_value_per_unit=your_pip_value,
)

if decision.take_trade:
    # decision.signal.entry_price / stop_loss / take_profit
    # decision.risk_decision.position_size_units
    # decision.trade_context -> pass straight into TradeRecord(**...) when
    # the trade later closes, so DB logging matches what live/risk actually decided
    order = your_mt5_execution_layer.place_order(decision.signal, decision.risk_decision)
```

When a position closes, run `analyze_trade(...)` and `store.insert_trade(...)`
(or `store.close_trade(...)` if you logged it at entry) so it feeds the
learning loop.

## Notes / next steps

- **Data**: bring your own historical OHLC(V) data (DatetimeIndex, UTC,
  columns `open/high/low/close/volume`) from your existing MT5 infrastructure
  for backtesting and walk-forward runs.
- **Strategy expansion**: add new strategies as needed — the registry in
  `strategies/__init__.py` is the only place a new one needs to be wired in.
- **Thresholds are config, not hardcoded assumptions**: `RiskConfig`,
  `PromotionCriteria`, `RetrainingPolicy`, and each strategy's constructor
  args are all tunable per your risk appetite and account size.
- Run `python tests/test_end_to_end.py` to see the full pipeline execute
  against synthetic data (useful as a smoke test after any change, and as a
  reference for how the pieces are meant to be wired together).

---

## V1.1 integration/safety upgrade

This package has been upgraded from the original prototype with several
production-integration fixes. See `CHANGELOG_V1_1.md` and
`INTEGRATION_GUIDE_AR.md` for details.

Important V1.1 behavior:

- Standard package imports now work from a FastAPI backend.
- Historical and live categorical features use the same encoding pipeline.
- The default AI confidence entry gate is 0.70.
- Live cold-start trading is disabled by default until a trained model is loaded.
- Candidate demo evidence is isolated by `model_version` before promotion.
- PostgreSQL is supported through `SQLAlchemyTradeStore`.
- MT5 broker symbol properties can be passed through `SymbolSpec` for safer sizing.
- Session classification is DST-aware using IANA time zones.

### Still intentionally outside this package

The engine still does **not** place MT5 orders, fetch broker data, or fetch an
economic calendar. Those belong to your existing platform/integration layer.
Multi-timeframe feature fusion, high-impact-news filtering, drift monitoring,
and broader model experimentation are recommended next-stage upgrades after
real historical-data validation.
