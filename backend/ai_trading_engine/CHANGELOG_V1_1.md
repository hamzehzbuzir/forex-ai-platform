# V1.1 Upgrade

- Fixed package imports for normal `from ai_trading_engine...` integration.
- Fixed live/training categorical feature skew using one shared feature pipeline.
- Default live confidence gate raised to 0.70.
- Cold-start live trading disabled by default until a trained model is loaded.
- Added user/account/model/run/timeframe/broker metadata to trade records.
- Added migration support for existing SQLite v0.1 learning DBs.
- Added PostgreSQL/SQLAlchemy trade store for FastAPI production integration.
- Candidate demo evidence is now isolated by `model_version`.
- Production comparison is isolated to the actual promoted model version.
- Added model artifact bundles and persistent retraining metadata.
- Added ML CV quality stage to promotion gate.
- Added MT5-style `SymbolSpec` risk sizing for JPY/metals/CFDs.
- Added DST-aware session classification using IANA time zones.
- Walk-forward validation now uses expanding chronological windows and prevents warmup trades from contaminating OOS results.
- Performance annualization now infers timeframe from DatetimeIndex when possible.
- Backtester explicitly closes final open trades and conservatively resolves same-bar SL/TP ambiguity.
