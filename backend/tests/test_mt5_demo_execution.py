from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import mt5_demo_execution as execution


@pytest.fixture(autouse=True)
def _isolated_execution_lock_dir(tmp_path, monkeypatch):
    # Every test here calls send_demo_market_order(), which now claims a
    # per-decision lock file under _IDEMPOTENCY_DIR before doing anything
    # else. Without this, test runs would write real lock files into the
    # project's actual data/learning/execution_locks/ directory.
    monkeypatch.setattr(execution, "_IDEMPOTENCY_DIR", tmp_path / "execution_locks")


def _order_kwargs() -> dict:
    return {
        "decision_id": uuid4(),
        "symbol": "EURUSD",
        "direction": "long",
        "volume": 0.01,
        "stop_loss": 1.0990,
        "take_profit": 1.1020,
        "expected_login": 123456,
        "expected_server": "Demo-Server",
    }


def _terminal() -> SimpleNamespace:
    return SimpleNamespace(
        connected=True,
        trade_allowed=True,
        tradeapi_disabled=False,
    )


def _account(
    *,
    trade_mode: int,
    balance: float = 10_000.0,
    equity: float = 10_000.0,
    currency: str = "USD",
) -> SimpleNamespace:
    return SimpleNamespace(
        login=123456,
        server="Demo-Server",
        trade_mode=trade_mode,
        trade_allowed=True,
        trade_expert=True,
        balance=balance,
        equity=equity,
        currency=currency,
    )


def test_demo_orders_are_disabled_by_default(monkeypatch):
    initialized = False

    def initialize(*, path):
        nonlocal initialized
        initialized = True
        return True

    monkeypatch.delenv("ALLOW_DEMO_ORDERS", raising=False)
    monkeypatch.setattr(execution.mt5, "initialize", initialize)

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="DEMO execution disabled",
    ):
        execution.send_demo_market_order(**_order_kwargs())

    assert initialized is False


def test_live_account_is_blocked_before_order_send(monkeypatch):
    order_sent = False

    def order_send(request):
        nonlocal order_sent
        order_sent = True
        raise AssertionError("order_send must not be called for a live account")

    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(execution.mt5, "initialize", lambda **kwargs: True)
    monkeypatch.setattr(execution.mt5, "terminal_info", _terminal)
    monkeypatch.setattr(
        execution.mt5,
        "account_info",
        lambda: _account(
            trade_mode=execution.mt5.ACCOUNT_TRADE_MODE_REAL,
        ),
    )
    monkeypatch.setattr(execution.mt5, "order_send", order_send)
    monkeypatch.setattr(execution.mt5, "shutdown", lambda: None)

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="LIVE/REAL account execution prohibited",
    ):
        execution.send_demo_market_order(**_order_kwargs())

    assert order_sent is False


def test_demo_order_runs_checks_and_returns_trade_tickets(monkeypatch):
    position_reads = iter(
        [
            [],
            [
                SimpleNamespace(
                    ticket=300,
                    symbol="EURUSD",
                    magic=560011,
                )
            ],
        ]
    )
    sent_requests: list[dict] = []

    symbol_info = SimpleNamespace(
        trade_mode=execution.mt5.SYMBOL_TRADE_MODE_FULL,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        point=0.0001,
        digits=5,
        trade_tick_size=0.0001,
        trade_tick_value_loss=1.0,
        trade_tick_value=1.0,
        trade_stops_level=0,
        trade_exemode=execution.mt5.SYMBOL_TRADE_EXECUTION_MARKET,
        filling_mode=2,
    )

    def order_send(request):
        sent_requests.append(request)
        return SimpleNamespace(
            retcode=execution.mt5.TRADE_RETCODE_DONE,
            comment="done",
            order=100,
            deal=200,
            price=1.1001,
        )

    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(execution.mt5, "initialize", lambda **kwargs: True)
    monkeypatch.setattr(execution.mt5, "terminal_info", _terminal)
    monkeypatch.setattr(
        execution.mt5,
        "account_info",
        lambda: _account(
            trade_mode=execution.mt5.ACCOUNT_TRADE_MODE_DEMO,
        ),
    )
    monkeypatch.setattr(execution.mt5, "positions_get", lambda: next(position_reads))
    monkeypatch.setattr(execution.mt5, "history_deals_get", lambda *args: [])
    monkeypatch.setattr(execution.mt5, "orders_get", lambda: [])
    monkeypatch.setattr(execution.mt5, "symbol_select", lambda *args: True)
    monkeypatch.setattr(execution.mt5, "symbol_info", lambda symbol: symbol_info)
    monkeypatch.setattr(
        execution.mt5,
        "symbol_info_tick",
        # MetaQuotes-Demo can publish a legitimate zero-spread quote.
        lambda symbol: SimpleNamespace(bid=1.1000, ask=1.1000),
    )
    monkeypatch.setattr(
        execution.mt5,
        "order_check",
        lambda request: SimpleNamespace(retcode=0, comment="ok"),
    )
    monkeypatch.setattr(execution.mt5, "order_send", order_send)
    monkeypatch.setattr(execution.mt5, "shutdown", lambda: None)

    result = execution.send_demo_market_order(
        **_order_kwargs(),
        max_open_positions=10,
    )

    assert result.accepted is True
    assert result.execution_state == "OPEN"
    assert result.order_ticket == 100
    assert result.deal_ticket == 200
    assert result.position_ticket == 300
    assert result.order_sent is True
    assert len(sent_requests) == 1
    assert sent_requests[0]["magic"] == 560011
    assert sent_requests[0]["sl"] == 1.099
    assert sent_requests[0]["tp"] == 1.102


def test_daily_loss_limit_blocks_before_order_send(monkeypatch):
    order_sent = False

    def order_send(request):
        nonlocal order_sent
        order_sent = True
        raise AssertionError("order_send must not run after the daily loss limit")

    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(execution.mt5, "initialize", lambda **kwargs: True)
    monkeypatch.setattr(execution.mt5, "terminal_info", _terminal)
    monkeypatch.setattr(
        execution.mt5,
        "account_info",
        lambda: _account(
            trade_mode=execution.mt5.ACCOUNT_TRADE_MODE_DEMO,
            balance=9_750.0,
            equity=9_750.0,
        ),
    )
    monkeypatch.setattr(
        execution.mt5,
        "history_deals_get",
        lambda *args: [
            SimpleNamespace(
                type=getattr(execution.mt5, "DEAL_TYPE_SELL", 1),
                profit=-245.0,
                commission=-5.0,
                swap=0.0,
                fee=0.0,
            )
        ],
    )
    monkeypatch.setattr(execution.mt5, "order_send", order_send)
    monkeypatch.setattr(execution.mt5, "shutdown", lambda: None)

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="DAILY_LOSS_LIMIT_REACHED",
    ):
        execution.send_demo_market_order(
            **_order_kwargs(),
            maximum_daily_loss_percent=2.0,
        )

    assert order_sent is False


def test_unavailable_daily_history_fails_closed(monkeypatch):
    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(execution.mt5, "initialize", lambda **kwargs: True)
    monkeypatch.setattr(execution.mt5, "terminal_info", _terminal)
    monkeypatch.setattr(
        execution.mt5,
        "account_info",
        lambda: _account(
            trade_mode=execution.mt5.ACCOUNT_TRADE_MODE_DEMO,
        ),
    )
    monkeypatch.setattr(execution.mt5, "history_deals_get", lambda *args: None)
    monkeypatch.setattr(execution.mt5, "shutdown", lambda: None)

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="Daily loss could not be verified",
    ):
        execution.send_demo_market_order(**_order_kwargs())


@pytest.mark.parametrize("symbol", ["XAUUSD", "XAUUSD.a", "GOLD"])
def test_gold_is_blocked_below_two_hundred_dollars(monkeypatch, symbol):
    order_sent = False

    def order_send(request):
        nonlocal order_sent
        order_sent = True
        raise AssertionError("order_send must not be called below the gold minimum")

    kwargs = _order_kwargs()
    kwargs["symbol"] = symbol

    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(execution.mt5, "initialize", lambda **kwargs: True)
    monkeypatch.setattr(execution.mt5, "terminal_info", _terminal)
    monkeypatch.setattr(
        execution.mt5,
        "account_info",
        lambda: _account(
            trade_mode=execution.mt5.ACCOUNT_TRADE_MODE_DEMO,
            balance=199.99,
            equity=205.0,
        ),
    )
    monkeypatch.setattr(execution.mt5, "order_send", order_send)
    monkeypatch.setattr(execution.mt5, "shutdown", lambda: None)

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="GOLD_MINIMUM_ACCOUNT_VALUE",
    ):
        execution.send_demo_market_order(**kwargs)

    assert order_sent is False


def test_gold_is_blocked_when_usd_value_cannot_be_verified(monkeypatch):
    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")
    monkeypatch.setattr(execution.mt5, "initialize", lambda **kwargs: True)
    monkeypatch.setattr(execution.mt5, "terminal_info", _terminal)
    monkeypatch.setattr(
        execution.mt5,
        "account_info",
        lambda: _account(
            trade_mode=execution.mt5.ACCOUNT_TRADE_MODE_DEMO,
            currency="EUR",
        ),
    )
    monkeypatch.setattr(execution.mt5, "shutdown", lambda: None)

    kwargs = _order_kwargs()
    kwargs["symbol"] = "XAUUSD"

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="GOLD_USD_VALUE_UNVERIFIED",
    ):
        execution.send_demo_market_order(**kwargs)


def test_more_than_ten_simultaneous_positions_is_rejected(monkeypatch):
    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")

    with pytest.raises(
        execution.MT5DemoExecutionError,
        match="between 1 and 10",
    ):
        execution.send_demo_market_order(
            **_order_kwargs(),
            max_open_positions=11,
        )
