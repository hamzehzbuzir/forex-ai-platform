"""Real tests for carry_trade's core logic: the swap-favorability gate
(only trade a direction with real positive carry) and the pullback-to-
EMA entry trigger. Confirms a symbol with no real carry edge never
fires regardless of price action, and that the entry only fires on
the actual pullback-and-recovery bar, not on every bar of an uptrend."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from ai_trading_engine.strategies.base import Direction
from ai_trading_engine.strategies.carry_trade import (
    DEFAULT_SWAP_LONG,
    DEFAULT_SWAP_SHORT,
    CarryTrade,
)
from app.services.ai_engine_adapter import AIEngineAdapter
from app.services.ai_signal_evaluation_log import OUTCOMES
from app.services.ai_strategy_schedule import STRATEGY_SCHEDULES


def _uptrend_with_pullback(
    pullback_bar_offset: int = 0, trend_bars: int = 215
) -> pd.DataFrame:
    # 220 bars: a clean, steady uptrend so EMA100 sits well below price,
    # then a pullback bar that dips through EMA20, then a recovery bar
    # that closes back above EMA20 - the intended trigger bar.
    rows = []
    price = 100.0
    for i in range(trend_bars):
        price += 0.05
        rows.append((price, price + 0.1, price - 0.1, price))
    # Pullback bar: wick dips well below recent closes (through EMA20).
    rows.append((price, price + 0.1, price - 3.0, price - 0.5))
    price -= 0.5
    # Recovery bar: closes back above the short EMA.
    rows.append((price, price + 1.0, price - 0.2, price + 0.8))

    index = pd.date_range("2026-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def _downtrend_with_pullback() -> pd.DataFrame:
    rows = []
    price = 200.0
    for i in range(215):
        price -= 0.05
        rows.append((price, price + 0.1, price - 0.1, price))
    rows.append((price, price + 3.0, price - 0.1, price + 0.5))
    price += 0.5
    rows.append((price, price + 0.2, price - 1.0, price - 0.8))

    index = pd.date_range("2026-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def test_no_signal_for_a_symbol_with_no_real_carry_edge():
    # EURUSD is negative carry both directions in the real snapshot -
    # must never fire regardless of how clean the uptrend looks.
    df = _uptrend_with_pullback()
    strategy = CarryTrade()

    assert strategy.generate_signal(df, "EURUSD") is None


def test_long_fires_on_pullback_recovery_for_a_positive_carry_symbol():
    # AUDUSD has real positive long carry in the default snapshot.
    df = _uptrend_with_pullback()
    strategy = CarryTrade()

    signal = strategy.generate_signal(df, "AUDUSD")

    assert signal is not None
    assert signal.direction == Direction.LONG
    assert signal.stop_loss < signal.entry_price < signal.take_profit


def test_short_fires_on_pullback_recovery_for_a_positive_short_carry_symbol():
    # Custom swap map: this symbol has positive SHORT carry specifically.
    df = _downtrend_with_pullback()
    strategy = CarryTrade(swap_long={"XYZUSD": -5.0}, swap_short={"XYZUSD": 4.0})

    signal = strategy.generate_signal(df, "XYZUSD")

    assert signal is not None
    assert signal.direction == Direction.SHORT
    assert signal.take_profit < signal.entry_price < signal.stop_loss


def test_custom_swap_map_overrides_the_default_snapshot():
    # Even AUDUSD (positive by default) must NOT fire if the caller
    # passes an explicit map saying otherwise - constructor args win.
    df = _uptrend_with_pullback()
    strategy = CarryTrade(swap_long={"AUDUSD": -1.0}, swap_short={"AUDUSD": -1.0})

    assert strategy.generate_signal(df, "AUDUSD") is None


def test_min_carry_points_threshold_is_enforced():
    df = _uptrend_with_pullback()
    strategy = CarryTrade(swap_long={"AUDUSD": 1.0}, swap_short={}, min_carry_points=2.0)

    assert strategy.generate_signal(df, "AUDUSD") is None


# --------------------------------------------------------------------
# AUDJPY: the one symbol carry_trade is approved on, and the live trap.
#
# The live runner used to build CarryTrade() bare. The default swap
# tables have no AUDJPY entry, so the swap read was 0.0 < 2.0 and the
# strategy returned None on every scan - the only validated strategy
# could never fire. The fix passes the broker's live swaps in.
# --------------------------------------------------------------------

# Broker snapshot the validated 4-year AUDJPY backtest recorded in its
# trade metadata (raw MT5 points, as backtest_carry_trade.py passes them).
AUDJPY_SWAP_LONG = 5.6
AUDJPY_SWAP_SHORT = -12.8


def test_audjpy_with_broker_swaps_emits_a_long_signal():
    df = _uptrend_with_pullback()
    strategy = CarryTrade(
        swap_long={"AUDJPY": AUDJPY_SWAP_LONG},
        swap_short={"AUDJPY": AUDJPY_SWAP_SHORT},
    )

    signal = strategy.generate_signal(df, "AUDJPY")

    assert signal is not None
    assert signal.direction == Direction.LONG
    assert signal.stop_loss < signal.entry_price < signal.take_profit
    assert signal.meta["swap_long"] == AUDJPY_SWAP_LONG


def test_setup_reason_states_swap_points_not_pips():
    # The swap maps hold raw MT5 points; pips are points / 10 on a 3- or
    # 5-digit quote, so "5.6 pips/day" overstated AUDJPY carry tenfold.
    long_signal = CarryTrade(
        swap_long={"AUDJPY": AUDJPY_SWAP_LONG},
        swap_short={"AUDJPY": AUDJPY_SWAP_SHORT},
    ).generate_signal(_uptrend_with_pullback(), "AUDJPY")
    short_signal = CarryTrade(
        swap_long={"XYZUSD": -5.0}, swap_short={"XYZUSD": 4.0}
    ).generate_signal(_downtrend_with_pullback(), "XYZUSD")

    assert long_signal.setup_reason.startswith("Positive carry (5.6 swap points/day)")
    assert short_signal.setup_reason.startswith("Positive carry (4.0 swap points/day)")
    for signal in (long_signal, short_signal):
        assert "pips" not in signal.setup_reason


def test_bare_carry_trade_never_fires_on_audjpy():
    # Documents the trap: without broker swaps the strategy sees no
    # carry on AUDJPY and stays silent, however clean the setup.
    df = _uptrend_with_pullback()

    assert CarryTrade().generate_signal(df, "AUDJPY") is None


def test_audjpy_is_not_in_the_default_swap_tables():
    # Adding it would make swap-free (Islamic) accounts trade the
    # strategy without the carry income its edge depends on. Live
    # callers must pass broker swaps instead.
    assert "AUDJPY" not in DEFAULT_SWAP_LONG
    assert "AUDJPY" not in DEFAULT_SWAP_SHORT


def test_defaults_match_the_validated_backtest_parameters():
    # The validated AUDJPY run (158 trades, ~4 years, PF 1.212) was
    # backtest_carry_trade.py --stop-atr-mult=4.5 with no other
    # override. The live runner passes only swaps, so every other
    # default must stay exactly what that run used.
    strategy = CarryTrade(swap_long={}, swap_short={})

    assert strategy.stop_atr_mult == 4.5
    assert strategy.reward_risk == 2.0
    assert strategy.pullback_recency_bars == 1
    assert strategy.min_carry_points == 2.0
    assert strategy.trend_ema_period == 100
    assert strategy.pullback_ema_period == 20
    assert strategy.atr_period == 14


# --------------------------------------------------------------------
# AIEngineAdapter: strategy_kwargs reach the strategy constructor.
# --------------------------------------------------------------------


def _frame_to_candles(df: pd.DataFrame) -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            timestamp=timestamp.to_pydatetime(),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=0.0,
        )
        for timestamp, row in df.iterrows()
    ]


def _audjpy_live_candles() -> list[SimpleNamespace]:
    # The adapter also needs the regime classifier's 250-bar lookback.
    return _frame_to_candles(_uptrend_with_pullback(trend_bars=300))


def _carry_kwargs() -> dict:
    return {
        "swap_long": {"AUDJPY": AUDJPY_SWAP_LONG},
        "swap_short": {"AUDJPY": AUDJPY_SWAP_SHORT},
    }


def test_adapter_builds_the_strategy_with_strategy_kwargs():
    strategy = AIEngineAdapter._build_selected_strategy(
        "carry_trade", _carry_kwargs()
    )

    assert isinstance(strategy, CarryTrade)
    assert strategy.swap_long == {"AUDJPY": AUDJPY_SWAP_LONG}
    assert strategy.swap_short == {"AUDJPY": AUDJPY_SWAP_SHORT}


def test_adapter_without_kwargs_still_builds_defaults():
    strategy = AIEngineAdapter._build_selected_strategy("carry_trade")

    assert strategy.swap_long is DEFAULT_SWAP_LONG


def test_adapter_passes_strategy_kwargs_through_analyze():
    adapter = AIEngineAdapter()
    candles = _audjpy_live_candles()

    with_swaps = adapter.analyze_selected_strategy(
        candles=candles,
        symbol="AUDJPY",
        strategy_name="carry_trade",
        strategy_kwargs=_carry_kwargs(),
    )
    bare = adapter.analyze_selected_strategy(
        candles=candles,
        symbol="AUDJPY",
        strategy_name="carry_trade",
    )

    assert with_swaps.signal_available is True
    assert with_swaps.direction == "long"
    assert with_swaps.indicators["swap_long"] == AUDJPY_SWAP_LONG
    assert bare.signal_available is False


# --------------------------------------------------------------------
# Runner wiring: live swap read, swap-free detection, adapter call.
# --------------------------------------------------------------------


class _FakeMT5:
    def __init__(
        self,
        *,
        initialize_ok: bool = True,
        login: int = 1001,
        server: str = "Demo-Server",
        symbol_info=None,
    ):
        self._initialize_ok = initialize_ok
        self._account = SimpleNamespace(login=login, server=server)
        self._symbol_info = symbol_info
        self.shutdown_calls = 0
        self.symbol_info_calls: list[str] = []

    def initialize(self, path=None):
        return self._initialize_ok

    def last_error(self):
        return (-1, "fake error")

    def account_info(self):
        return self._account

    def symbol_info(self, symbol):
        self.symbol_info_calls.append(symbol)
        return self._symbol_info

    def shutdown(self):
        self.shutdown_calls += 1


@pytest.fixture
def runner():
    # The runner imports the Windows-only MetaTrader5 package; the pure
    # strategy and adapter tests above must still run without it.
    pytest.importorskip("MetaTrader5")
    from scripts import ai_demo_learning_runner

    return ai_demo_learning_runner


def _read_with(runner, monkeypatch, fake: _FakeMT5) -> dict:
    monkeypatch.setattr(runner, "mt5", fake)
    return runner.read_symbol_swaps(
        symbol="AUDJPY", expected_login=1001, expected_server="Demo-Server"
    )


def test_swap_read_returns_raw_mt5_points(runner, monkeypatch):
    fake = _FakeMT5(
        symbol_info=SimpleNamespace(
            swap_long=AUDJPY_SWAP_LONG, swap_short=AUDJPY_SWAP_SHORT, swap_mode=1
        )
    )

    result = _read_with(runner, monkeypatch, fake)

    # Same units the backtest passes: no /10 pip conversion.
    assert result == {
        "error": None,
        "swap_long": AUDJPY_SWAP_LONG,
        "swap_short": AUDJPY_SWAP_SHORT,
        "swap_mode": 1,
    }
    assert fake.symbol_info_calls == ["AUDJPY"]
    assert fake.shutdown_calls == 1


def test_swap_read_survives_symbol_info_returning_none(runner, monkeypatch):
    fake = _FakeMT5(symbol_info=None)

    result = _read_with(runner, monkeypatch, fake)

    assert "returned None" in result["error"]
    assert fake.shutdown_calls == 1


def test_swap_read_refuses_a_different_account(runner, monkeypatch):
    fake = _FakeMT5(
        login=9999,
        symbol_info=SimpleNamespace(swap_long=5.6, swap_short=-12.8),
    )

    result = _read_with(runner, monkeypatch, fake)

    assert result["error"] == "MT5 login changed."
    assert fake.symbol_info_calls == []


def test_swap_read_reports_failed_initialize(runner, monkeypatch):
    result = _read_with(runner, monkeypatch, _FakeMT5(initialize_ok=False))

    assert result["error"].startswith("MT5 initialize failed")


def test_swap_read_rejects_non_numeric_swap(runner, monkeypatch):
    fake = _FakeMT5(symbol_info=SimpleNamespace(swap_long=None, swap_short=-1.0))

    result = _read_with(runner, monkeypatch, fake)

    assert "not a number" in result["error"]
    assert fake.shutdown_calls == 1


def test_swap_decision_builds_kwargs_for_the_scanned_symbol(runner):
    kwargs, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={
            "error": None,
            "swap_long": 5.6,
            "swap_short": -12.8,
            "swap_mode": 1,
        },
    )

    assert skip is None
    assert kwargs == _carry_kwargs()


def test_swap_free_account_is_skipped_with_a_reason(runner):
    kwargs, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={"error": None, "swap_long": 0.0, "swap_short": 0.0},
    )

    assert kwargs is None
    assert skip["reject_reason"] == "SWAP_FREE_NO_CARRY"
    assert skip["outcome"] == "SWAP_UNSUITABLE"
    assert skip["meta"]["swap_long"] == 0.0


def test_disabled_swap_mode_is_swap_free_even_with_nonzero_swaps(runner):
    # SYMBOL_SWAP_MODE_DISABLED (0): no swap is charged or paid, so the
    # reported 5.6 / -12.8 points are not income the strategy can earn.
    kwargs, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={
            "error": None,
            "swap_long": 5.6,
            "swap_short": -12.8,
            "swap_mode": 0,
        },
    )

    assert kwargs is None
    assert skip["outcome"] == "SWAP_UNSUITABLE"
    assert skip["reject_reason"] == "SWAP_FREE_NO_CARRY"
    assert skip["meta"]["swap_mode"] == 0
    assert skip["meta"]["swap_long"] == 5.6


def test_swap_modes_other_than_points_fail_closed(runner):
    # carry_trade's direction and min_carry_points=2.0 were measured in raw
    # points (SYMBOL_SWAP_MODE_POINTS = 1). Swaps in deposit or margin
    # currency, an interest percentage, a reopen mode, or an unreadable
    # mode are numbers in another unit, so the strategy is skipped.
    for swap_mode in (2, 3, 4, 5, 6, 7, 8, None):
        kwargs, skip = runner.carry_trade_swap_decision(
            symbol="AUDJPY",
            swap_read={
                "error": None,
                "swap_long": 5.6,
                "swap_short": -12.8,
                "swap_mode": swap_mode,
            },
        )

        assert kwargs is None, swap_mode
        assert skip["outcome"] == "SWAP_UNSUITABLE"
        assert skip["reject_reason"] == "SWAP_UNITS_NOT_POINTS"
        assert skip["meta"]["swap_mode"] == swap_mode
        assert skip["meta"]["swap_long"] == 5.6


def test_points_swap_mode_is_the_only_one_that_trades(runner):
    kwargs, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={
            "error": None,
            "swap_long": 5.6,
            "swap_short": -12.8,
            "swap_mode": runner.SYMBOL_SWAP_MODE_POINTS,
        },
    )

    assert skip is None
    assert kwargs == _carry_kwargs()


def test_swap_free_wins_over_units_when_both_apply(runner):
    # Zero is zero in any unit: a swap-free account with an unreadable
    # mode is reported as swap-free, the clearer reason.
    _, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={"error": None, "swap_long": 0.0, "swap_short": 0.0, "swap_mode": None},
    )

    assert skip["reject_reason"] == "SWAP_FREE_NO_CARRY"


def test_swap_mode_constant_matches_the_metatrader5_package(runner):
    import MetaTrader5

    assert (
        runner.SYMBOL_SWAP_MODE_DISABLED
        == MetaTrader5.SYMBOL_SWAP_MODE_DISABLED
    )
    assert (
        runner.SYMBOL_SWAP_MODE_POINTS
        == MetaTrader5.SYMBOL_SWAP_MODE_POINTS
    )


def test_unavailable_swap_is_skipped_never_defaulted(runner):
    kwargs, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={"error": "symbol_info(AUDJPY) returned None"},
    )

    assert kwargs is None
    assert skip["outcome"] == "ERROR"
    assert skip["reject_reason"] == "SWAP_INFO_UNAVAILABLE"


def test_skip_evaluations_use_known_outcomes(runner):
    for swap_read in (
        {"error": "boom"},
        {"error": None, "swap_long": 0.0, "swap_short": 0.0},
        {"error": None, "swap_long": 5.6, "swap_short": -12.8, "swap_mode": 5},
    ):
        _, skip = runner.carry_trade_swap_decision(
            symbol="AUDJPY", swap_read=swap_read
        )
        assert skip["outcome"] in OUTCOMES


def test_swap_term_skips_are_not_reported_as_an_unapproved_strategy(runner):
    # carry_trade is approved; the account's swap terms are what rule it
    # out, so the Diagnostics page must not say "Strategy not approved".
    assert "SWAP_UNSUITABLE" in OUTCOMES
    for swap_read in (
        {"error": None, "swap_long": 0.0, "swap_short": 0.0, "swap_mode": 1},
        {"error": None, "swap_long": 5.6, "swap_short": -12.8, "swap_mode": 0},
        {"error": None, "swap_long": 5.6, "swap_short": -12.8, "swap_mode": 2},
    ):
        _, skip = runner.carry_trade_swap_decision(
            symbol="AUDJPY", swap_read=swap_read
        )
        assert skip["outcome"] != "NOT_VALIDATED"
        assert skip["outcome"] == "SWAP_UNSUITABLE"


def test_runner_analyze_passes_live_swaps_to_the_adapter(runner):
    batch = SimpleNamespace(
        candles=_audjpy_live_candles(), symbol="AUDJPY", context_candles={}
    )

    analysis = runner.analyze_strategy(
        adapter=AIEngineAdapter(),
        schedule=STRATEGY_SCHEDULES["carry_trade"],
        batch=batch,
        strategy_kwargs=_carry_kwargs(),
    )

    assert analysis.signal_available is True
    assert analysis.direction == "long"


def test_runner_analyze_fails_closed_on_an_adapter_without_kwargs(runner):
    class _OldAdapter:
        def analyze_selected_strategy(self, *, candles, symbol, strategy_name):
            raise AssertionError("must not be called without its live inputs")

    batch = SimpleNamespace(candles=[], symbol="AUDJPY", context_candles={})

    with pytest.raises(RuntimeError, match="strategy_kwargs"):
        runner.analyze_strategy(
            adapter=_OldAdapter(),
            schedule=STRATEGY_SCHEDULES["carry_trade"],
            batch=batch,
            strategy_kwargs=_carry_kwargs(),
        )


# --------------------------------------------------------------------
# scan_symbol end to end, with MT5 and the database faked out.
# --------------------------------------------------------------------


def _patch_scan(runner, monkeypatch, *, swap_read: dict):
    candles = _audjpy_live_candles()
    batch = SimpleNamespace(
        symbol="AUDJPY",
        candles=candles,
        context_candles={"H4": candles[-50:]},
        bid=100.0,
        ask=100.02,
        spread_price=0.02,
    )
    calls: dict[str, list] = {"swap_reads": [], "evaluations": [], "analyze": []}

    async def fake_mt5_to_thread(func, **kwargs):
        if func is runner.read_multi_timeframe_candles:
            return batch
        if func is runner.read_symbol_swaps:
            calls["swap_reads"].append(kwargs)
            return swap_read
        raise AssertionError(f"unexpected MT5 call {func}")

    async def fake_risk_limits():
        return {"ai_trading_enabled": True, "risk_per_trade_percent": 0.25}

    def no_database():
        raise RuntimeError("no database in this test")

    async def fake_persist(*, batch, evaluations):
        calls["evaluations"].extend(evaluations)

    def fake_analyze(**kwargs):
        calls["analyze"].append(kwargs)
        return SimpleNamespace(
            to_dict=lambda: {
                "signal_available": False,
                "market_regime": "trending",
                "setup_reason": "test",
            }
        )

    monkeypatch.setattr(runner, "mt5_to_thread", fake_mt5_to_thread)
    monkeypatch.setattr(runner, "load_dynamic_risk_limits", fake_risk_limits)
    monkeypatch.setattr(runner, "AsyncSessionLocal", no_database)
    monkeypatch.setattr(runner, "persist_signal_evaluations", fake_persist)
    monkeypatch.setattr(runner, "analyze_strategy", fake_analyze)
    return calls


async def _scan(runner):
    return await runner.scan_symbol(
        symbol="AUDJPY",
        primary_timeframe="H1",
        schedules=(STRATEGY_SCHEDULES["carry_trade"],),
        login=1001,
        server="Demo-Server",
    )


async def test_scan_passes_live_broker_swaps_to_carry_trade(runner, monkeypatch):
    calls = _patch_scan(
        runner,
        monkeypatch,
        swap_read={"error": None, "swap_long": 5.6, "swap_short": -12.8, "swap_mode": 1},
    )

    assert await _scan(runner) is None

    assert calls["swap_reads"] == [
        {"symbol": "AUDJPY", "expected_login": 1001, "expected_server": "Demo-Server"}
    ]
    assert len(calls["analyze"]) == 1
    assert calls["analyze"][0]["strategy_kwargs"] == _carry_kwargs()
    assert calls["evaluations"] == []


async def test_scan_records_swap_free_account_and_does_not_analyze(runner, monkeypatch):
    calls = _patch_scan(
        runner,
        monkeypatch,
        swap_read={"error": None, "swap_long": 0.0, "swap_short": 0.0, "swap_mode": 1},
    )

    assert await _scan(runner) is None

    assert calls["analyze"] == []
    [evaluation] = calls["evaluations"]
    assert evaluation["strategy"] == "carry_trade"
    assert evaluation["symbol"] == "AUDJPY"
    assert evaluation["timeframe"] == "H1"
    assert evaluation["outcome"] == "SWAP_UNSUITABLE"
    assert evaluation["reject_reason"] == "SWAP_FREE_NO_CARRY"


async def test_scan_records_disabled_swap_mode_and_does_not_analyze(
    runner, monkeypatch
):
    calls = _patch_scan(
        runner,
        monkeypatch,
        swap_read={"error": None, "swap_long": 5.6, "swap_short": -12.8, "swap_mode": 0},
    )

    assert await _scan(runner) is None

    assert calls["analyze"] == []
    [evaluation] = calls["evaluations"]
    assert evaluation["outcome"] == "SWAP_UNSUITABLE"
    assert evaluation["reject_reason"] == "SWAP_FREE_NO_CARRY"
    assert evaluation["meta"]["swap_mode"] == 0


async def test_scan_skips_swaps_not_quoted_in_points_and_does_not_analyze(
    runner, monkeypatch
):
    calls = _patch_scan(
        runner,
        monkeypatch,
        swap_read={"error": None, "swap_long": 2.4, "swap_short": -3.1, "swap_mode": 5},
    )

    assert await _scan(runner) is None

    assert calls["analyze"] == []
    [evaluation] = calls["evaluations"]
    assert evaluation["outcome"] == "SWAP_UNSUITABLE"
    assert evaluation["reject_reason"] == "SWAP_UNITS_NOT_POINTS"
    assert evaluation["meta"]["swap_mode"] == 5


async def test_scan_skips_carry_trade_when_symbol_info_is_missing(runner, monkeypatch):
    calls = _patch_scan(
        runner,
        monkeypatch,
        swap_read={"error": "symbol_info(AUDJPY) returned None: (-1, 'x')"},
    )

    assert await _scan(runner) is None

    assert calls["analyze"] == []
    [evaluation] = calls["evaluations"]
    assert evaluation["outcome"] == "ERROR"
    assert evaluation["reject_reason"] == "SWAP_INFO_UNAVAILABLE"
    assert "returned None" in evaluation["meta"]["error"]


def test_evaluation_row_accepts_the_swap_skip_record(runner):
    # The record scan_symbol builds must be a valid evaluation row, so
    # the Diagnostics page actually receives it.
    from app.services.ai_signal_evaluation_log import build_evaluation_row

    _, skip = runner.carry_trade_swap_decision(
        symbol="AUDJPY",
        swap_read={"error": None, "swap_long": 0.0, "swap_short": 0.0},
    )
    row = build_evaluation_row(
        account_id="14c447f0-134a-4219-a4a7-0f6dcb7cb73e",
        symbol="AUDJPY",
        strategy="carry_trade",
        timeframe="H1",
        direction="",
        **skip,
    )

    # Kept as-is, not coerced to ERROR as an unknown outcome would be.
    assert row["outcome"] == "SWAP_UNSUITABLE"
    assert row["reject_reason"] == "SWAP_FREE_NO_CARRY"
    assert row["meta"]["swap_short"] == 0.0
