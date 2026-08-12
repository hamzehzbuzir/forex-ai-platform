from __future__ import annotations

import os
from dataclasses import dataclass
from threading import Lock

from app.integrations.mt5 import mt5


class MT5DemoOrderCheckError(RuntimeError):
    """Safety or broker validation failure."""


_MT5_ORDER_CHECK_LOCK = Lock()


@dataclass(frozen=True)
class DemoOrderCheckResult:
    approved: bool

    login_masked: str
    server: str

    symbol: str
    direction: str

    volume: float
    price: float
    stop_loss: float
    take_profit: float

    spread_points: float
    stop_distance_points: float

    filling_mode: int

    retcode: int
    comment: str

    balance: float
    equity: float
    margin_free: float
    margin_after_check: float
    margin_free_after_check: float

    order_check_performed: bool = True
    order_sent: bool = False
    mode: str = "DEMO_ORDER_CHECK_ONLY"


def _terminal_path() -> str:

    return os.getenv(
        "MT5_TERMINAL_PATH",
        r"C:\Program Files\MetaTrader 5\terminal64.exe",
    )


def _masked_login(
    login: int,
) -> str:

    value = str(login)

    return (
        "****" + value[-4:]
        if len(value) >= 4
        else "****"
    )


def _normalise_direction(
    direction: str,
) -> str:

    value = (
        str(direction)
        .strip()
        .lower()
    )

    if value in {
        "long",
        "buy",
    }:
        return "long"

    if value in {
        "short",
        "sell",
    }:
        return "short"

    raise MT5DemoOrderCheckError(
        "Direction must be long/buy "
        "or short/sell."
    )


def _validate_volume(
    *,
    volume: float,
    minimum: float,
    maximum: float,
    step: float,
) -> float:

    volume = float(volume)
    minimum = float(minimum)
    maximum = float(maximum)
    step = float(step)


    if volume <= 0:
        raise MT5DemoOrderCheckError(
            "Volume must be positive."
        )


    if volume < minimum:
        raise MT5DemoOrderCheckError(
            f"Volume {volume} is below broker "
            f"minimum {minimum}."
        )


    if volume > maximum:
        raise MT5DemoOrderCheckError(
            f"Volume {volume} exceeds broker "
            f"maximum {maximum}."
        )


    if step <= 0:
        raise MT5DemoOrderCheckError(
            "Broker volume_step is invalid."
        )


    units = (
        (volume - minimum)
        / step
    )

    if abs(
        units - round(units)
    ) > 1e-6:

        raise MT5DemoOrderCheckError(
            f"Volume {volume} does not align "
            f"with broker step {step}."
        )


    return volume


def _select_filling_mode(
    info,
) -> int:
    """
    Select filling mode according to broker
    symbol properties.

    RETURN is not allowed for Market Execution.
    """

    execution_mode = int(
        info.trade_exemode
    )

    filling_flags = int(
        info.filling_mode
    )


    market_execution = getattr(
        mt5,
        "SYMBOL_TRADE_EXECUTION_MARKET",
        2,
    )

    symbol_fok = getattr(
        mt5,
        "SYMBOL_FILLING_FOK",
        1,
    )

    symbol_ioc = getattr(
        mt5,
        "SYMBOL_FILLING_IOC",
        2,
    )


    # RETURN is valid for Request, Instant,
    # and Exchange execution.
    if execution_mode != market_execution:

        return mt5.ORDER_FILLING_RETURN


    # Market Execution:
    # RETURN is forbidden.
    if (
        filling_flags
        & symbol_ioc
    ) == symbol_ioc:

        return mt5.ORDER_FILLING_IOC


    if (
        filling_flags
        & symbol_fok
    ) == symbol_fok:

        return mt5.ORDER_FILLING_FOK


    raise MT5DemoOrderCheckError(
        "No supported market-order filling "
        "mode is available for this symbol."
    )


def check_demo_market_order(
    *,
    symbol: str,
    direction: str,
    volume: float,

    stop_loss: float,
    take_profit: float,

    expected_login: int | None = None,
    expected_server: str | None = None,

    max_open_positions: int = 1,

    max_spread_fraction_of_stop: float = 0.15,

    deviation_points: int = 20,

    magic: int = 560011,
) -> DemoOrderCheckResult:
    """
    Perform a REAL broker-side MT5 order_check.

    HARD SAFETY:
    - DEMO account only
    - account identity verification supported
    - account trading must be allowed
    - expert trading must be allowed
    - live bid/ask required
    - symbol must permit market orders
    - mandatory SL and TP
    - broker stop distance checked
    - broker lot limits checked
    - spread/stop ratio checked
    - open position limit checked
    - broker filling mode respected

    THIS FUNCTION NEVER CALLS order_send().
    """

    symbol = (
        str(symbol)
        .strip()
        .upper()
    )

    if not symbol:

        raise MT5DemoOrderCheckError(
            "Symbol is required."
        )


    direction = _normalise_direction(
        direction
    )


    if max_open_positions < 1:

        raise MT5DemoOrderCheckError(
            "max_open_positions must be >= 1."
        )


    if (
        max_spread_fraction_of_stop <= 0
        or max_spread_fraction_of_stop > 1
    ):

        raise MT5DemoOrderCheckError(
            "Invalid spread/stop safety ratio."
        )


    with _MT5_ORDER_CHECK_LOCK:

        if not mt5.initialize(
            path=_terminal_path()
        ):

            code, message = (
                mt5.last_error()
            )

            raise MT5DemoOrderCheckError(
                "MT5 initialize failed: "
                f"{code} - {message}"
            )


        try:

            account = mt5.account_info()

            if account is None:

                raise MT5DemoOrderCheckError(
                    "MT5 account_info unavailable."
                )


            login = int(
                account.login
            )

            server = str(
                account.server or ""
            )


            # ----------------------------------
            # Selected account identity
            # ----------------------------------

            if (
                expected_login is not None
                and login
                != int(expected_login)
            ):

                raise MT5DemoOrderCheckError(
                    "Active MT5 login does not "
                    "match selected account."
                )


            if (
                expected_server is not None
                and server
                != str(expected_server)
            ):

                raise MT5DemoOrderCheckError(
                    "Active MT5 server does not "
                    "match selected account."
                )


            # ----------------------------------
            # DEMO hard gate
            # ----------------------------------

            demo_mode = getattr(
                mt5,
                "ACCOUNT_TRADE_MODE_DEMO",
                None,
            )

            if demo_mode is None:

                raise MT5DemoOrderCheckError(
                    "MetaTrader5 package does not "
                    "expose DEMO account constant."
                )


            if int(
                account.trade_mode
            ) != int(
                demo_mode
            ):

                raise MT5DemoOrderCheckError(
                    "HARD BLOCK: account is not DEMO."
                )


            if not bool(
                account.trade_allowed
            ):

                raise MT5DemoOrderCheckError(
                    "Trading is not allowed "
                    "for this MT5 account."
                )


            if not bool(
                account.trade_expert
            ):

                raise MT5DemoOrderCheckError(
                    "Expert/API trading is not "
                    "allowed for this MT5 account."
                )


            # ----------------------------------
            # No uncontrolled exposure
            # ----------------------------------

            positions = (
                mt5.positions_get()
            )

            if positions is None:

                raise MT5DemoOrderCheckError(
                    "Could not read open positions: "
                    f"{mt5.last_error()}"
                )


            if len(
                positions
            ) >= max_open_positions:

                raise MT5DemoOrderCheckError(
                    "Open-position safety limit "
                    f"reached ({len(positions)}/"
                    f"{max_open_positions})."
                )


            # ----------------------------------
            # Symbol
            # ----------------------------------

            if not mt5.symbol_select(
                symbol,
                True,
            ):

                raise MT5DemoOrderCheckError(
                    f"Could not select {symbol}: "
                    f"{mt5.last_error()}"
                )


            info = mt5.symbol_info(
                symbol
            )

            if info is None:

                raise MT5DemoOrderCheckError(
                    f"symbol_info unavailable "
                    f"for {symbol}."
                )


            trade_mode = int(
                info.trade_mode
            )


            disabled_mode = getattr(
                mt5,
                "SYMBOL_TRADE_MODE_DISABLED",
                0,
            )

            long_only_mode = getattr(
                mt5,
                "SYMBOL_TRADE_MODE_LONGONLY",
                1,
            )

            short_only_mode = getattr(
                mt5,
                "SYMBOL_TRADE_MODE_SHORTONLY",
                2,
            )

            close_only_mode = getattr(
                mt5,
                "SYMBOL_TRADE_MODE_CLOSEONLY",
                3,
            )


            if trade_mode in {
                disabled_mode,
                close_only_mode,
            }:

                raise MT5DemoOrderCheckError(
                    f"{symbol} does not currently "
                    "allow opening positions."
                )


            if (
                direction == "long"
                and trade_mode
                == short_only_mode
            ):

                raise MT5DemoOrderCheckError(
                    f"{symbol} is SHORT-only."
                )


            if (
                direction == "short"
                and trade_mode
                == long_only_mode
            ):

                raise MT5DemoOrderCheckError(
                    f"{symbol} is LONG-only."
                )


            # ----------------------------------
            # Order capabilities
            # ----------------------------------

            order_mode = int(
                info.order_mode
            )

            market_flag = getattr(
                mt5,
                "SYMBOL_ORDER_MARKET",
                1,
            )

            sl_flag = getattr(
                mt5,
                "SYMBOL_ORDER_SL",
                16,
            )

            tp_flag = getattr(
                mt5,
                "SYMBOL_ORDER_TP",
                32,
            )


            if (
                order_mode
                & market_flag
            ) != market_flag:

                raise MT5DemoOrderCheckError(
                    f"{symbol} does not allow "
                    "market orders."
                )


            if (
                order_mode
                & sl_flag
            ) != sl_flag:

                raise MT5DemoOrderCheckError(
                    f"{symbol} does not allow "
                    "Stop Loss."
                )


            if (
                order_mode
                & tp_flag
            ) != tp_flag:

                raise MT5DemoOrderCheckError(
                    f"{symbol} does not allow "
                    "Take Profit."
                )


            # ----------------------------------
            # Broker volume
            # ----------------------------------

            volume = _validate_volume(
                volume=volume,
                minimum=float(
                    info.volume_min
                ),
                maximum=float(
                    info.volume_max
                ),
                step=float(
                    info.volume_step
                ),
            )


            # ----------------------------------
            # LIVE quote
            # ----------------------------------

            tick = mt5.symbol_info_tick(
                symbol
            )

            if tick is None:

                raise MT5DemoOrderCheckError(
                    f"Live tick unavailable "
                    f"for {symbol}."
                )


            bid = float(
                tick.bid
            )

            ask = float(
                tick.ask
            )


            if (
                bid <= 0.0
                or ask <= 0.0
                or ask <= bid
            ):

                raise MT5DemoOrderCheckError(
                    "Invalid live Bid/Ask. "
                    "Market may be closed or "
                    "quote unavailable."
                )


            point = float(
                info.point
            )

            if point <= 0:

                raise MT5DemoOrderCheckError(
                    "Invalid broker point size."
                )


            digits = int(
                info.digits
            )


            if direction == "long":

                order_type = (
                    mt5.ORDER_TYPE_BUY
                )

                price = ask

            else:

                order_type = (
                    mt5.ORDER_TYPE_SELL
                )

                price = bid


            price = round(
                price,
                digits,
            )

            stop_loss = round(
                float(stop_loss),
                digits,
            )

            take_profit = round(
                float(take_profit),
                digits,
            )


            if (
                stop_loss <= 0.0
                or take_profit <= 0.0
            ):

                raise MT5DemoOrderCheckError(
                    "SL and TP are mandatory."
                )


            # ----------------------------------
            # SL/TP geometry
            # ----------------------------------

            if direction == "long":

                if not (
                    stop_loss
                    < price
                    < take_profit
                ):

                    raise MT5DemoOrderCheckError(
                        "Invalid LONG geometry: "
                        "SL < price < TP required."
                    )

            else:

                if not (
                    take_profit
                    < price
                    < stop_loss
                ):

                    raise MT5DemoOrderCheckError(
                        "Invalid SHORT geometry: "
                        "TP < price < SL required."
                    )


            stop_distance_points = (
                abs(
                    price - stop_loss
                )
                / point
            )


            tp_distance_points = (
                abs(
                    take_profit - price
                )
                / point
            )


            broker_min_stop_points = float(
                info.trade_stops_level
            )


            if (
                broker_min_stop_points > 0
                and stop_distance_points
                < broker_min_stop_points
            ):

                raise MT5DemoOrderCheckError(
                    "Stop Loss is inside broker "
                    "minimum stop distance."
                )


            if (
                broker_min_stop_points > 0
                and tp_distance_points
                < broker_min_stop_points
            ):

                raise MT5DemoOrderCheckError(
                    "Take Profit is inside broker "
                    "minimum stop distance."
                )


            # ----------------------------------
            # Spread safety
            # ----------------------------------

            spread_points = (
                (ask - bid)
                / point
            )


            if stop_distance_points <= 0:

                raise MT5DemoOrderCheckError(
                    "Stop distance is zero."
                )


            spread_fraction = (
                spread_points
                / stop_distance_points
            )


            if (
                spread_fraction
                > max_spread_fraction_of_stop
            ):

                raise MT5DemoOrderCheckError(
                    "Spread is too large relative "
                    "to stop distance: "
                    f"{spread_fraction:.3f} > "
                    f"{max_spread_fraction_of_stop:.3f}"
                )


            # ----------------------------------
            # Filling mode
            # ----------------------------------

            filling_mode = (
                _select_filling_mode(
                    info
                )
            )


            # ----------------------------------
            # REQUEST
            #
            # order_check ONLY.
            # ----------------------------------

            request = {
                "action": (
                    mt5.TRADE_ACTION_DEAL
                ),

                "symbol": symbol,

                "volume": volume,

                "type": order_type,

                "price": price,

                "sl": stop_loss,

                "tp": take_profit,

                "deviation": int(
                    deviation_points
                ),

                "magic": int(
                    magic
                ),

                "comment": (
                    "AI_DEMO_CHECK"
                ),

                "type_time": (
                    mt5.ORDER_TIME_GTC
                ),

                "type_filling": (
                    filling_mode
                ),
            }


            check = mt5.order_check(
                request
            )


            if check is None:

                raise MT5DemoOrderCheckError(
                    "MT5 order_check returned None: "
                    f"{mt5.last_error()}"
                )


            retcode = int(
                check.retcode
            )

            comment = str(
                check.comment or ""
            )


            approved = (
                retcode == 0
            )


            return DemoOrderCheckResult(
                approved=approved,

                login_masked=_masked_login(
                    login
                ),

                server=server,

                symbol=symbol,
                direction=direction,

                volume=volume,

                price=price,

                stop_loss=stop_loss,

                take_profit=take_profit,

                spread_points=float(
                    spread_points
                ),

                stop_distance_points=float(
                    stop_distance_points
                ),

                filling_mode=int(
                    filling_mode
                ),

                retcode=retcode,

                comment=comment,

                balance=float(
                    account.balance
                ),

                equity=float(
                    account.equity
                ),

                margin_free=float(
                    account.margin_free
                ),

                margin_after_check=float(
                    check.margin
                ),

                margin_free_after_check=float(
                    check.margin_free
                ),

                order_check_performed=True,
                order_sent=False,

                mode=(
                    "DEMO_ORDER_CHECK_ONLY"
                ),
            )


        finally:

            mt5.shutdown()
