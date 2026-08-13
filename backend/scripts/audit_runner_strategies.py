from __future__ import annotations

from app.services.ai_engine_adapter import AIEngineAdapter
from app.services.ai_strategy_schedule import (
    strategies_due_for,
    watcher_timeframes,
)
from app.services.mt5_multi_timeframe import read_multi_timeframe_candles


def main() -> None:
    adapter = AIEngineAdapter()
    symbols = ("GBPUSD", "EURUSD", "USDJPY", "AUDUSD", "XAUUSD")
    seen: set[str] = set()
    errors: list[str] = []

    for timeframe in watcher_timeframes():
        for symbol in symbols:
            schedules = strategies_due_for(timeframe, symbol=symbol)
            if not schedules:
                continue
            try:
                batch = read_multi_timeframe_candles(
                    symbol=symbol,
                    timeframe=timeframe,
                    primary_count=320,
                    context_count=160,
                    require_live_quote=True,
                )
            except Exception as exc:
                errors.append(f"{symbol} {timeframe}: {type(exc).__name__}: {exc}")
                continue

            for schedule in schedules:
                seen.add(schedule.strategy_name)
                context = {
                    key: value
                    for key, value in batch.context_candles.items()
                    if key in schedule.context_timeframes
                }
                try:
                    result = adapter.analyze_selected_strategy(
                        candles=batch.candles,
                        symbol=batch.symbol,
                        strategy_name=schedule.strategy_name,
                        context_candles=context,
                    )
                    state = "SIGNAL" if result.signal_available else "WAIT"
                    reason = result.setup_reason or "valid setup found"
                    print(
                        f"{symbol} {timeframe} | {schedule.strategy_name} | "
                        f"{state} | regime={result.market_regime} | {reason}"
                    )
                except Exception as exc:
                    errors.append(
                        f"{symbol} {timeframe} {schedule.strategy_name}: "
                        f"{type(exc).__name__}: {exc}"
                    )

    expected = set(AIEngineAdapter.available_strategies())
    missing = sorted(expected - seen)
    print(f"AUDITED_STRATEGIES={len(seen)}/{len(expected)}")
    print(f"ERRORS={len(errors)}")
    for error in errors:
        print(f"ERROR | {error}")
    if missing:
        print("MISSING | " + ", ".join(missing))
    if errors or missing:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
