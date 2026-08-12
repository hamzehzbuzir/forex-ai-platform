from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from app.services.mt5_trade_reconstruction import (
    DEAL_ENTRY_IN,
    DEAL_ENTRY_INOUT,
    DEAL_ENTRY_OUT,
    DEAL_TYPE_BUY,
    DEAL_TYPE_SELL,
    reconstruct_closed_trades,
)


@dataclass
class Deal:
    deal_ticket: int
    position_id: int | None

    deal_type: int
    entry_type: int

    symbol: str | None

    volume: float
    price: float

    commission: float = 0.0
    swap: float = 0.0
    profit: float = 0.0
    fee: float = 0.0

    executed_at: datetime = datetime(
        2026,
        1,
        1,
        tzinfo=timezone.utc,
    )

    time_msc: int | None = None


def t(
    hour: int,
) -> datetime:

    return datetime(
        2026,
        1,
        1,
        hour,
        0,
        tzinfo=timezone.utc,
    )


def test_simple_buy_trade():

    deals = [
        Deal(
            deal_ticket=1,
            position_id=100,
            deal_type=DEAL_TYPE_BUY,
            entry_type=DEAL_ENTRY_IN,
            symbol="EURUSD",
            volume=1.0,
            price=1.1000,
            commission=-1.0,
            executed_at=t(10),
        ),
        Deal(
            deal_ticket=2,
            position_id=100,
            deal_type=DEAL_TYPE_SELL,
            entry_type=DEAL_ENTRY_OUT,
            symbol="EURUSD",
            volume=1.0,
            price=1.1100,
            commission=-1.0,
            profit=100.0,
            executed_at=t(11),
        ),
    ]

    trades = reconstruct_closed_trades(
        deals
    )

    assert len(trades) == 1

    trade = trades[0]

    assert trade.position_id == 100
    assert trade.side == "BUY"
    assert trade.volume == pytest.approx(1.0)

    assert trade.average_entry_price == pytest.approx(
        1.1000
    )

    assert trade.average_exit_price == pytest.approx(
        1.1100
    )

    assert trade.gross_profit == pytest.approx(
        100.0
    )

    assert trade.commission == pytest.approx(
        -2.0
    )

    assert trade.net_profit == pytest.approx(
        98.0
    )


def test_partial_close_becomes_one_closed_trade():

    deals = [
        Deal(
            deal_ticket=10,
            position_id=200,
            deal_type=DEAL_TYPE_BUY,
            entry_type=DEAL_ENTRY_IN,
            symbol="XAUUSD",
            volume=1.0,
            price=2000.0,
            executed_at=t(9),
        ),
        Deal(
            deal_ticket=11,
            position_id=200,
            deal_type=DEAL_TYPE_SELL,
            entry_type=DEAL_ENTRY_OUT,
            symbol="XAUUSD",
            volume=0.4,
            price=2010.0,
            profit=40.0,
            executed_at=t(10),
        ),
        Deal(
            deal_ticket=12,
            position_id=200,
            deal_type=DEAL_TYPE_SELL,
            entry_type=DEAL_ENTRY_OUT,
            symbol="XAUUSD",
            volume=0.6,
            price=2020.0,
            profit=60.0,
            executed_at=t(11),
        ),
    ]

    trades = reconstruct_closed_trades(
        deals
    )

    assert len(trades) == 1

    trade = trades[0]

    assert trade.volume == pytest.approx(
        1.0
    )

    assert trade.gross_profit == pytest.approx(
        100.0
    )

    assert trade.average_exit_price == pytest.approx(
        2016.0
    )

    assert trade.close_deal_tickets == (
        11,
        12,
    )


def test_open_trade_is_not_reported_closed():

    deals = [
        Deal(
            deal_ticket=20,
            position_id=300,
            deal_type=DEAL_TYPE_BUY,
            entry_type=DEAL_ENTRY_IN,
            symbol="GBPUSD",
            volume=0.5,
            price=1.2500,
            executed_at=t(10),
        )
    ]

    trades = reconstruct_closed_trades(
        deals
    )

    assert trades == []


def test_non_trading_balance_deal_is_ignored():

    deals = [
        Deal(
            deal_ticket=30,
            position_id=None,
            deal_type=2,
            entry_type=DEAL_ENTRY_IN,
            symbol=None,
            volume=0.0,
            price=0.0,
            profit=3000.0,
            executed_at=t(8),
        )
    ]

    trades = reconstruct_closed_trades(
        deals
    )

    assert trades == []


def test_reversal_closes_old_and_opens_new_side():

    deals = [
        Deal(
            deal_ticket=40,
            position_id=400,
            deal_type=DEAL_TYPE_BUY,
            entry_type=DEAL_ENTRY_IN,
            symbol="EURUSD",
            volume=1.0,
            price=1.1000,
            commission=-1.0,
            executed_at=t(9),
        ),

        # SELL 1.5 closes BUY 1.0
        # and opens SELL 0.5.
        Deal(
            deal_ticket=41,
            position_id=400,
            deal_type=DEAL_TYPE_SELL,
            entry_type=DEAL_ENTRY_INOUT,
            symbol="EURUSD",
            volume=1.5,
            price=1.1100,
            commission=-1.5,
            profit=100.0,
            executed_at=t(10),
        ),

        # Close the new SELL 0.5.
        Deal(
            deal_ticket=42,
            position_id=400,
            deal_type=DEAL_TYPE_BUY,
            entry_type=DEAL_ENTRY_OUT,
            symbol="EURUSD",
            volume=0.5,
            price=1.1050,
            commission=-0.5,
            profit=50.0,
            executed_at=t(11),
        ),
    ]

    trades = reconstruct_closed_trades(
        deals
    )

    assert len(trades) == 2

    newest = trades[0]
    oldest = trades[1]

    assert oldest.side == "BUY"
    assert oldest.volume == pytest.approx(
        1.0
    )

    assert oldest.gross_profit == pytest.approx(
        100.0
    )

    # Opening commission -1.0 plus
    # 1.0 / 1.5 of reversal commission.
    assert oldest.commission == pytest.approx(
        -2.0
    )

    assert oldest.net_profit == pytest.approx(
        98.0
    )

    assert newest.side == "SELL"
    assert newest.volume == pytest.approx(
        0.5
    )

    assert newest.gross_profit == pytest.approx(
        50.0
    )

    # Remaining 0.5 / 1.5 of reversal
    # commission is attached to new SELL.
    assert newest.commission == pytest.approx(
        -1.0
    )

    assert newest.net_profit == pytest.approx(
        49.0
    )


def test_deals_are_sorted_before_reconstruction():

    deals = [
        Deal(
            deal_ticket=52,
            position_id=500,
            deal_type=DEAL_TYPE_SELL,
            entry_type=DEAL_ENTRY_OUT,
            symbol="USDJPY",
            volume=1.0,
            price=151.0,
            profit=80.0,
            executed_at=t(12),
        ),
        Deal(
            deal_ticket=51,
            position_id=500,
            deal_type=DEAL_TYPE_BUY,
            entry_type=DEAL_ENTRY_IN,
            symbol="USDJPY",
            volume=1.0,
            price=150.0,
            executed_at=t(10),
        ),
    ]

    trades = reconstruct_closed_trades(
        deals
    )

    assert len(trades) == 1

    assert trades[0].net_profit == pytest.approx(
        80.0
    )
