from dataclasses import dataclass

import pytest

from app.services.mt5_trade_analytics import (
    calculate_trade_analytics,
)


@dataclass
class Trade:
    net_profit: float

    commission: float = 0.0
    swap: float = 0.0
    fee: float = 0.0


def test_empty_analytics():

    result = calculate_trade_analytics(
        []
    )

    assert result.total_trades == 0

    assert result.wins == 0
    assert result.losses == 0
    assert result.break_even == 0

    assert result.win_rate is None

    assert result.net_profit == pytest.approx(
        0.0
    )

    assert result.average_win is None
    assert result.average_loss is None
    assert result.profit_factor is None


def test_wins_losses_and_break_even():

    trades = [
        Trade(
            net_profit=100.0,
            commission=-2.0,
        ),
        Trade(
            net_profit=50.0,
            commission=-1.0,
        ),
        Trade(
            net_profit=-40.0,
            commission=-1.0,
        ),
        Trade(
            net_profit=-10.0,
            commission=-1.0,
        ),
        Trade(
            net_profit=0.0,
        ),
    ]

    result = calculate_trade_analytics(
        trades
    )

    assert result.total_trades == 5

    assert result.wins == 2
    assert result.losses == 2
    assert result.break_even == 1

    assert result.win_rate == pytest.approx(
        50.0
    )

    assert result.winning_profit == pytest.approx(
        150.0
    )

    assert result.losing_profit == pytest.approx(
        -50.0
    )

    assert result.net_profit == pytest.approx(
        100.0
    )

    assert result.average_win == pytest.approx(
        75.0
    )

    assert result.average_loss == pytest.approx(
        -25.0
    )

    assert result.profit_factor == pytest.approx(
        3.0
    )


def test_break_even_is_excluded_from_win_rate():

    trades = [
        Trade(net_profit=20.0),
        Trade(net_profit=-10.0),
        Trade(net_profit=0.0),
        Trade(net_profit=0.0),
    ]

    result = calculate_trade_analytics(
        trades
    )

    assert result.total_trades == 4

    assert result.wins == 1
    assert result.losses == 1
    assert result.break_even == 2

    assert result.win_rate == pytest.approx(
        50.0
    )


def test_only_wins_have_no_finite_profit_factor():

    trades = [
        Trade(net_profit=100.0),
        Trade(net_profit=50.0),
    ]

    result = calculate_trade_analytics(
        trades
    )

    assert result.wins == 2
    assert result.losses == 0

    assert result.win_rate == pytest.approx(
        100.0
    )

    assert result.profit_factor is None

    assert result.average_win == pytest.approx(
        75.0
    )

    assert result.average_loss is None


def test_only_losses():

    trades = [
        Trade(net_profit=-20.0),
        Trade(net_profit=-30.0),
    ]

    result = calculate_trade_analytics(
        trades
    )

    assert result.wins == 0
    assert result.losses == 2

    assert result.win_rate == pytest.approx(
        0.0
    )

    assert result.net_profit == pytest.approx(
        -50.0
    )

    assert result.average_win is None

    assert result.average_loss == pytest.approx(
        -25.0
    )

    assert result.profit_factor == pytest.approx(
        0.0
    )


def test_trading_costs_are_preserved():

    trades = [
        Trade(
            net_profit=40.0,
            commission=-2.0,
            swap=-1.0,
            fee=-0.5,
        ),
        Trade(
            net_profit=-10.0,
            commission=-2.0,
            swap=0.0,
            fee=-0.5,
        ),
    ]

    result = calculate_trade_analytics(
        trades
    )

    assert result.commission == pytest.approx(
        -4.0
    )

    assert result.swap == pytest.approx(
        -1.0
    )

    assert result.fee == pytest.approx(
        -1.0
    )

    assert result.trading_costs == pytest.approx(
        -6.0
    )

    assert result.net_profit == pytest.approx(
        30.0
    )
