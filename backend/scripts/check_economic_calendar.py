from app.services.economic_news_guard import EconomicNewsGuard


def main() -> None:
    guard = EconomicNewsGuard.from_env()
    failed = False
    for symbol in ("GBPUSD", "EURUSD", "USDJPY", "AUDUSD", "XAUUSD"):
        decision = guard.evaluate(symbol=symbol)
        print(f"{symbol}: {decision.reason_code} - {decision.message}")
        if decision.reason_code in {"NEWS_CALENDAR_UNAVAILABLE", "NEWS_CALENDAR_STALE"}:
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
