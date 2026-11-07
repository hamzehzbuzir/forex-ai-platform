from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.integrations.mt5 import mt5 as real_mt5
from app.services import mt5_demo_trade_management as tm


# ==========================================================
# Pure calculation: calculate_progress_percent
# ==========================================================


def test_progress_percent_buy_halfway_to_target():
    progress = tm.calculate_progress_percent(
        side="BUY", entry_price=100.0, current_price=105.0, take_profit=110.0
    )
    assert progress == pytest.approx(50.0)


def test_progress_percent_sell_halfway_to_target():
    progress = tm.calculate_progress_percent(
        side="SELL", entry_price=100.0, current_price=95.0, take_profit=90.0
    )
    assert progress == pytest.approx(50.0)


def test_progress_percent_buy_beyond_tp_can_exceed_100():
    progress = tm.calculate_progress_percent(
        side="BUY", entry_price=100.0, current_price=115.0, take_profit=110.0
    )
    assert progress == pytest.approx(150.0)


def test_progress_percent_buy_underwater_is_negative():
    progress = tm.calculate_progress_percent(
        side="BUY", entry_price=100.0, current_price=95.0, take_profit=110.0
    )
    assert progress == pytest.approx(-50.0)


def test_progress_percent_rejects_invalid_buy_geometry():
    with pytest.raises(tm.MT5DemoTradeManagementError):
        tm.calculate_progress_percent(
            side="BUY", entry_price=100.0, current_price=105.0, take_profit=100.0
        )


def test_progress_percent_rejects_unknown_side():
    with pytest.raises(tm.MT5DemoTradeManagementError):
        tm.calculate_progress_percent(
            side="HOLD", entry_price=100.0, current_price=105.0, take_profit=110.0
        )


# ==========================================================
# Pure calculation: profit_protection_reason
# ==========================================================


def test_no_protection_below_every_tier():
    assert tm.profit_protection_reason(
        peak_progress_percent=65.0, current_progress_percent=64.0, floating_profit=10.0
    ) is None


def test_70_tier_fires_only_once_dropped_to_60_or_below():
    assert tm.profit_protection_reason(
        peak_progress_percent=72.0, current_progress_percent=61.0, floating_profit=10.0
    ) is None
    assert tm.profit_protection_reason(
        peak_progress_percent=72.0, current_progress_percent=60.0, floating_profit=10.0
    ) == "PROFIT_PROTECTION_70_TO_60"


def test_80_tier_fires_only_once_dropped_to_60_or_below():
    # A peak of 85 alone (current still at 65) must not trigger the 80 tier
    # (needs <=60) nor be caught by the 70 tier (peak>=70 but current>60).
    assert tm.profit_protection_reason(
        peak_progress_percent=85.0, current_progress_percent=65.0, floating_profit=10.0
    ) is None
    assert tm.profit_protection_reason(
        peak_progress_percent=85.0, current_progress_percent=60.0, floating_profit=10.0
    ) == "PROFIT_PROTECTION_80_TO_60"


def test_90_tier_fires_once_dropped_to_70_and_takes_priority_over_lower_tiers():
    assert tm.profit_protection_reason(
        peak_progress_percent=95.0, current_progress_percent=71.0, floating_profit=10.0
    ) is None
    # A peak of 95 retracing all the way to 65 still matches the 90 tier's
    # <=70 condition first - it must report the 90 tier, not the 80 or 70
    # tier (all of which would also technically match at current=65).
    assert tm.profit_protection_reason(
        peak_progress_percent=95.0, current_progress_percent=65.0, floating_profit=10.0
    ) == "PROFIT_PROTECTION_90_TO_70"


def test_protection_never_fires_while_not_actually_profitable():
    """User rule: only ever close for profit protection while floating
    profit is still positive - never turn this into a loss-taking trigger.
    """
    assert tm.profit_protection_reason(
        peak_progress_percent=95.0, current_progress_percent=65.0, floating_profit=0.0
    ) is None
    assert tm.profit_protection_reason(
        peak_progress_percent=95.0, current_progress_percent=65.0, floating_profit=-5.0
    ) is None


def test_protection_requires_current_progress_still_positive():
    # peak_progress_percent >= 90 and current <= 70 is technically satisfied
    # by a deeply negative current_progress_percent too, but the ">0" guard
    # exists so protection doesn't fire once the trade has round-tripped
    # into red territory (even if floating_profit hasn't gone negative yet
    # due to spread/swap timing).
    assert tm.profit_protection_reason(
        peak_progress_percent=95.0, current_progress_percent=-5.0, floating_profit=1.0
    ) is None


# ==========================================================
# Pure calculation: _break_even_or_better / _can_move_to_entry
# ==========================================================


def test_break_even_or_better_buy():
    assert tm._break_even_or_better(side="BUY", stop_loss=100.0, entry_price=100.0, point=0.01) is True
    assert tm._break_even_or_better(side="BUY", stop_loss=100.5, entry_price=100.0, point=0.01) is True
    assert tm._break_even_or_better(side="BUY", stop_loss=99.0, entry_price=100.0, point=0.01) is False


def test_break_even_or_better_sell():
    assert tm._break_even_or_better(side="SELL", stop_loss=100.0, entry_price=100.0, point=0.01) is True
    assert tm._break_even_or_better(side="SELL", stop_loss=99.5, entry_price=100.0, point=0.01) is True
    assert tm._break_even_or_better(side="SELL", stop_loss=101.0, entry_price=100.0, point=0.01) is False


def test_break_even_or_better_false_when_no_stop_loss_set():
    assert tm._break_even_or_better(side="BUY", stop_loss=0.0, entry_price=100.0, point=0.01) is False


def test_can_move_to_entry_respects_broker_stops_level():
    info = SimpleNamespace(trade_stops_level=10, trade_freeze_level=0)
    # Only 5 points away - inside the broker's minimum stop distance.
    assert tm._can_move_to_entry(current_price=100.05, entry_price=100.0, point=0.01, info=info) is False
    # 20 points away - clear of the minimum.
    assert tm._can_move_to_entry(current_price=100.20, entry_price=100.0, point=0.01, info=info) is True


def test_can_move_to_entry_true_when_broker_reports_no_restriction():
    info = SimpleNamespace(trade_stops_level=0, trade_freeze_level=0)
    assert tm._can_move_to_entry(current_price=100.001, entry_price=100.0, point=0.01, info=info) is True


def test_position_side_maps_mt5_type_correctly():
    buy_position = SimpleNamespace(type=real_mt5.POSITION_TYPE_BUY)
    sell_position = SimpleNamespace(type=real_mt5.POSITION_TYPE_SELL)
    assert tm._position_side(buy_position) == "BUY"
    assert tm._position_side(sell_position) == "SELL"


def test_position_side_rejects_unknown_type():
    with pytest.raises(tm.MT5DemoTradeManagementError):
        tm._position_side(SimpleNamespace(type=99))


# ==========================================================
# Full integration: manage_demo_position()
# ==========================================================


class _FakeMT5:
    def __init__(
        self,
        *,
        position,
        symbol_info,
        tick,
        account_login=555,
        account_server="Broker-Demo",
        account_trade_mode=None,
        order_send_retcode=None,
        order_check_retcode=0,
        m1_rates=None,
    ):
        self._m1_rates = m1_rates
        self._position = position
        self._symbol_info = symbol_info
        self._tick = tick
        self._account_login = account_login
        self._account_server = account_server
        self._account_trade_mode = (
            account_trade_mode if account_trade_mode is not None else real_mt5.ACCOUNT_TRADE_MODE_DEMO
        )
        self._order_send_retcode = (
            order_send_retcode if order_send_retcode is not None else real_mt5.TRADE_RETCODE_DONE
        )
        self._order_check_retcode = order_check_retcode
        self.sent_requests: list[dict] = []

    def __getattr__(self, name):
        return getattr(real_mt5, name)

    def initialize(self, path=None):
        return True

    def shutdown(self):
        return None

    def last_error(self):
        return (0, "no error")

    def terminal_info(self):
        return SimpleNamespace(connected=True, trade_allowed=True, tradeapi_disabled=False)

    def account_info(self):
        return SimpleNamespace(
            login=self._account_login,
            server=self._account_server,
            trade_mode=self._account_trade_mode,
            trade_allowed=True,
            trade_expert=True,
        )

    def positions_get(self, ticket=None):
        if self._position is None:
            return ()
        return (self._position,)

    def symbol_info(self, symbol):
        return self._symbol_info

    def symbol_info_tick(self, symbol):
        return self._tick

    def order_check(self, request):
        return SimpleNamespace(retcode=self._order_check_retcode, comment="")

    def order_send(self, request):
        self.sent_requests.append(request)
        return SimpleNamespace(retcode=self._order_send_retcode, comment="")

    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        # Never reach the real terminal from a test.
        return self._m1_rates


def _make_position(
    *,
    ticket=10000001,
    magic=tm.MAGIC,
    comment="AI_DEMO_trend",
    volume=0.10,
    symbol="XAUUSD",
    side_type=None,
    price_open=2400.0,
    tp=2420.0,
    sl=0.0,
    profit=10.0,
):
    return SimpleNamespace(
        ticket=ticket,
        magic=magic,
        comment=comment,
        volume=volume,
        symbol=symbol,
        type=side_type if side_type is not None else real_mt5.POSITION_TYPE_BUY,
        price_open=price_open,
        tp=tp,
        sl=sl,
        profit=profit,
    )


def _symbol_info():
    return SimpleNamespace(
        point=0.01, digits=2, trade_stops_level=0, trade_freeze_level=0, trade_exemode=2
    )


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    monkeypatch.setattr(tm, "STATE_DIR", tmp_path)


@pytest.fixture(autouse=True)
def _allow_demo_orders(monkeypatch):
    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "true")


def test_manage_returns_closed_when_position_no_longer_exists(monkeypatch):
    fake = _FakeMT5(position=None, symbol_info=_symbol_info(), tick=SimpleNamespace(bid=2410.0, ask=2410.2))
    monkeypatch.setattr(tm, "mt5", fake)

    result = tm.manage_demo_position(
        account_id="test-account", terminal_path="unused", position_ticket=10000001, expected_login=555, expected_server="Broker-Demo"
    )

    assert result.position_open is False
    assert result.progress_percent is None


def test_manage_moves_sl_to_entry_at_50_percent_progress(monkeypatch):
    position = _make_position(price_open=2400.0, tp=2420.0, sl=0.0)
    fake = _FakeMT5(
        position=position, symbol_info=_symbol_info(), tick=SimpleNamespace(bid=2411.0, ask=2411.2)
    )
    monkeypatch.setattr(tm, "mt5", fake)

    result = tm.manage_demo_position(
        account_id="test-account", terminal_path="unused", position_ticket=10000001, expected_login=555, expected_server="Broker-Demo"
    )

    assert result.event == "BREAK_EVEN_50"
    assert result.break_even_active is True
    assert result.position_open is True

    assert len(fake.sent_requests) == 1
    sl_request = fake.sent_requests[0]
    assert sl_request["action"] == real_mt5.TRADE_ACTION_SLTP
    assert sl_request["sl"] == pytest.approx(2400.0)


def test_manage_closes_position_on_profit_protection_retracement(monkeypatch, tmp_path):
    state_path = tmp_path / "test-account.json"
    monkeypatch.setattr(tm, "STATE_DIR", tmp_path)

    # Pre-seed state as if a previous cycle already saw this position peak
    # at 95% progress with break-even already active - mirrors what a long
    # winning run followed by a sharp pullback looks like in production.
    import json

    state_path.write_text(
        json.dumps({"10000002": {"peak_progress_percent": 95.0, "break_even_active": True}}),
        encoding="utf-8",
    )

    # Current price now only 65% of the way to TP - a pullback from the 95%
    # peak that should trigger PROFIT_PROTECTION_90_TO_70.
    position = _make_position(ticket=10000002, price_open=2400.0, tp=2420.0, sl=2400.0, profit=25.0)
    fake = _FakeMT5(
        position=position, symbol_info=_symbol_info(), tick=SimpleNamespace(bid=2413.0, ask=2413.2)
    )
    monkeypatch.setattr(tm, "mt5", fake)

    result = tm.manage_demo_position(
        account_id="test-account", terminal_path="unused", position_ticket=10000002, expected_login=555, expected_server="Broker-Demo"
    )

    assert result.event == "PROFIT_PROTECTION_90_TO_70"
    assert result.close_reason == "PROFIT_PROTECTION_90_TO_70"
    assert result.position_open is False

    assert len(fake.sent_requests) == 1
    close_request = fake.sent_requests[0]
    # A BUY position must be closed with a SELL order, never a BUY.
    assert close_request["type"] == real_mt5.ORDER_TYPE_SELL
    assert close_request["action"] == real_mt5.TRADE_ACTION_DEAL

    persisted = json.loads(state_path.read_text(encoding="utf-8"))
    assert persisted["10000002"]["closed_by_manager"] is True
    assert persisted["10000002"]["last_action"] == "PROFIT_PROTECTION_90_TO_70"


def test_manage_rejects_position_not_owned_by_this_system(monkeypatch):
    position = _make_position(magic=999999)
    fake = _FakeMT5(position=position, symbol_info=_symbol_info(), tick=SimpleNamespace(bid=2411.0, ask=2411.2))
    monkeypatch.setattr(tm, "mt5", fake)

    with pytest.raises(tm.MT5DemoTradeManagementError, match="HARD BLOCK"):
        tm.manage_demo_position(
            account_id="test-account", terminal_path="unused", position_ticket=10000001, expected_login=555, expected_server="Broker-Demo"
        )


def test_manage_refuses_to_run_against_a_real_money_account(monkeypatch):
    position = _make_position()
    fake = _FakeMT5(
        position=position,
        symbol_info=_symbol_info(),
        tick=SimpleNamespace(bid=2411.0, ask=2411.2),
        account_trade_mode=real_mt5.ACCOUNT_TRADE_MODE_REAL,
    )
    monkeypatch.setattr(tm, "mt5", fake)

    with pytest.raises(tm.MT5DemoTradeManagementError, match="not DEMO"):
        tm.manage_demo_position(
            account_id="test-account", terminal_path="unused", position_ticket=10000001, expected_login=555, expected_server="Broker-Demo"
        )


def test_manage_blocked_when_allow_demo_orders_is_off(monkeypatch):
    monkeypatch.setenv("ALLOW_DEMO_ORDERS", "false")
    position = _make_position(price_open=2400.0, tp=2420.0, sl=0.0)
    fake = _FakeMT5(position=position, symbol_info=_symbol_info(), tick=SimpleNamespace(bid=2411.0, ask=2411.2))
    monkeypatch.setattr(tm, "mt5", fake)

    with pytest.raises(tm.MT5DemoTradeManagementError, match="ALLOW_DEMO_ORDERS"):
        tm.manage_demo_position(
            account_id="test-account", terminal_path="unused", position_ticket=10000001, expected_login=555, expected_server="Broker-Demo"
        )


# ==========================================================
# Multi-account state isolation
# ==========================================================
# MT5 ticket numbers are only unique within one broker/terminal - two
# different accounts can legitimately hold a position with the identical
# ticket number. These lock in that per-account state files never mix.


def test_two_accounts_with_the_same_ticket_number_do_not_collide(tmp_path):
    tm._save_state(
        "account-a",
        {"777": {"peak_progress_percent": 90.0, "closed_by_manager": True}},
    )
    tm._save_state(
        "account-b",
        {"777": {"peak_progress_percent": 10.0, "closed_by_manager": False}},
    )

    actions_a = tm.get_management_actions("account-a", 777)
    actions_b = tm.get_management_actions("account-b", 777)

    state_a = tm._load_state("account-a")
    state_b = tm._load_state("account-b")

    assert state_a["777"]["peak_progress_percent"] == 90.0
    assert state_b["777"]["peak_progress_percent"] == 10.0
    assert actions_a == []
    assert actions_b == []
    assert tm._state_path("account-a") != tm._state_path("account-b")
    assert tm._state_path("account-a").exists()
    assert tm._state_path("account-b").exists()


# ==========================================================
# Hold-to-target positions (carry_trade)
# ==========================================================
# carry_trade was validated holding every trade to its own stop or target.
# For such a position the manager must not move the stop to break-even,
# close on an M1 reversal, or close on a peak retracement.


def _m1_swing_break_rates():
    """A steady M1 uptrend, then a sharp multi-bar selloff: breaks the
    recent swing low with RSI weak, which market_reversal_reason flags as
    REVERSAL_SWING_BREAK_RSI_CONFIRMED for a BUY."""
    up = [2400.0 + i * 0.5 for i in range(60)]
    down = [up[-1] - (i + 1) * 3.0 for i in range(10)]
    closes = up + down
    opens = [closes[0]] + closes[:-1]
    return [
        {
            "open": o,
            "high": max(o, c) + 0.2,
            "low": min(o, c) - 0.2,
            "close": c,
        }
        for o, c in zip(opens, closes)
    ]


def _seed_peak(tmp_path, ticket: int, peak: float) -> None:
    import json

    (tmp_path / "test-account.json").write_text(
        json.dumps({str(ticket): {"peak_progress_percent": peak, "break_even_active": False}}),
        encoding="utf-8",
    )


def _profitable_position_every_rule_wants_to_act_on(monkeypatch, tmp_path):
    # Seeded peak 95%, now 65% of the way to TP: past the 50% break-even
    # trigger, inside the 90->70 retracement tier, in profit, and the M1
    # candles show a confirmed swing break.
    ticket = 10000003
    _seed_peak(tmp_path, ticket, 95.0)
    position = _make_position(
        ticket=ticket, comment="AI_DEMO_1a2b3c4d", price_open=2400.0, tp=2420.0, sl=2390.0, profit=26.0
    )
    fake = _FakeMT5(
        position=position,
        symbol_info=_symbol_info(),
        tick=SimpleNamespace(bid=2413.0, ask=2413.2),
        m1_rates=_m1_swing_break_rates(),
    )
    monkeypatch.setattr(tm, "mt5", fake)
    return ticket, fake


def _manage(ticket, **kwargs):
    return tm.manage_demo_position(
        account_id="test-account",
        terminal_path="unused",
        position_ticket=ticket,
        expected_login=555,
        expected_server="Broker-Demo",
        **kwargs,
    )


def test_m1_fixture_really_is_a_reversal():
    import pandas as pd

    assert tm.market_reversal_reason(
        side="BUY", candles=pd.DataFrame(_m1_swing_break_rates())
    ) == "REVERSAL_SWING_BREAK_RSI_CONFIRMED"


def test_hold_to_target_position_is_not_closed_and_its_stop_is_not_moved(monkeypatch, tmp_path):
    ticket, fake = _profitable_position_every_rule_wants_to_act_on(monkeypatch, tmp_path)

    result = _manage(ticket, hold_to_target=True)

    assert result.position_open is True
    assert result.event is None
    assert result.close_reason is None
    assert result.break_even_active is False
    # No SL/TP modification and no closing deal was sent.
    assert fake.sent_requests == []
    assert result.management_actions == ()
    # MAE/MFE inputs are still reported to the runner.
    assert result.current_price == pytest.approx(2413.0)
    assert result.entry_price == pytest.approx(2400.0)
    assert result.take_profit == pytest.approx(2420.0)
    assert result.peak_progress_percent == pytest.approx(95.0)


def test_same_position_without_hold_to_target_is_still_managed(monkeypatch, tmp_path):
    ticket, fake = _profitable_position_every_rule_wants_to_act_on(monkeypatch, tmp_path)

    result = _manage(ticket)

    assert result.position_open is False
    assert result.close_reason == "REVERSAL_SWING_BREAK_RSI_CONFIRMED"
    # Break-even first, then the closing deal.
    assert [r["action"] for r in fake.sent_requests] == [
        real_mt5.TRADE_ACTION_SLTP,
        real_mt5.TRADE_ACTION_DEAL,
    ]
    assert fake.sent_requests[0]["sl"] == pytest.approx(2400.0)
    assert fake.sent_requests[1]["type"] == real_mt5.ORDER_TYPE_SELL


def test_peak_retracement_alone_does_not_close_a_hold_to_target_position(monkeypatch, tmp_path):
    # No candle data, so only the 90->70 retracement tier would fire.
    ticket = 10000004
    _seed_peak(tmp_path, ticket, 95.0)
    position = _make_position(ticket=ticket, price_open=2400.0, tp=2420.0, sl=2400.0, profit=26.0)
    fake = _FakeMT5(position=position, symbol_info=_symbol_info(), tick=SimpleNamespace(bid=2413.0, ask=2413.2))
    monkeypatch.setattr(tm, "mt5", fake)

    held = _manage(ticket, hold_to_target=True)
    assert held.position_open is True
    assert fake.sent_requests == []


def test_hold_to_target_is_remembered_for_the_ticket(monkeypatch, tmp_path):
    # A later call that could not tell the strategy (hold_to_target left
    # at its default) must not start managing a carry position.
    ticket, fake = _profitable_position_every_rule_wants_to_act_on(monkeypatch, tmp_path)

    _manage(ticket, hold_to_target=True)
    later = _manage(ticket)

    assert later.position_open is True
    assert fake.sent_requests == []
    assert tm._load_state("test-account")[str(ticket)]["hold_to_target"] is True
