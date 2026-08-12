"""
Adaptive Multi-Timeframe Trend Breakout.

Core strategy:
- trades confirmed channel breakouts
- requires directional trend
- requires ADX trend strength
- normalizes breakout strength using ATR
- ATR based SL
- minimum 2R target

The current Strategy interface remains backward-compatible.
A dedicated multi-timeframe method is included for the platform
adapter to call with higher-timeframe context.

This strategy NEVER sends an order.
"""

from __future__ import annotations

from typing import Optional

import pandas as pd

from ai_trading_engine.indicators.technical import (
    adx,
    atr,
    ema,
)

from .base import (
    Direction,
    Signal,
    Strategy,
)


class AdaptiveMultiTimeframeBreakout(Strategy):

    name = "adaptive_multi_timeframe_breakout"

    min_bars_required = 260

    suitable_regimes = (
        "trending",
        "volatile",
    )

    def __init__(
        self,
        *,
        trend_ema_period: int = 100,
        channel_period: int = 20,
        atr_period: int = 14,
        adx_period: int = 14,
        minimum_adx: float = 22.0,
        minimum_breakout_atr: float = 0.10,
        atr_stop_multiplier: float = 1.5,
        reward_risk: float = 2.0,
    ) -> None:

        self.trend_ema_period = (
            trend_ema_period
        )

        self.channel_period = (
            channel_period
        )

        self.atr_period = atr_period

        self.adx_period = adx_period

        self.minimum_adx = minimum_adx

        self.minimum_breakout_atr = (
            minimum_breakout_atr
        )

        self.atr_stop_multiplier = (
            atr_stop_multiplier
        )

        self.reward_risk = reward_risk


    @staticmethod
    def _clamp(
        value: float,
        minimum: float = 0.0,
        maximum: float = 1.0,
    ) -> float:

        return max(
            minimum,
            min(maximum, value),
        )


    def _trend_snapshot(
        self,
        df: pd.DataFrame,
    ) -> dict[str, float | str] | None:

        if len(df) < self.trend_ema_period + 5:
            return None

        trend_ema = ema(
            df["close"],
            self.trend_ema_period,
        )

        atr_series = atr(
            df,
            self.atr_period,
        )

        adx_series = adx(
            df,
            self.adx_period,
        )

        current_ema = float(
            trend_ema.iloc[-1]
        )

        previous_ema = float(
            trend_ema.iloc[-4]
        )

        current_atr = float(
            atr_series.iloc[-1]
        )

        current_adx = float(
            adx_series.iloc[-1]
        )

        price = float(
            df["close"].iloc[-1]
        )

        if (
            pd.isna(current_ema)
            or pd.isna(previous_ema)
            or pd.isna(current_atr)
            or pd.isna(current_adx)
            or current_atr <= 0.0
        ):
            return None

        ema_slope = (
            current_ema
            - previous_ema
        )

        if (
            price > current_ema
            and ema_slope > 0.0
        ):
            direction = "up"

        elif (
            price < current_ema
            and ema_slope < 0.0
        ):
            direction = "down"

        else:
            direction = "flat"

        return {
            "direction": direction,
            "ema": current_ema,
            "ema_slope": ema_slope,
            "atr": current_atr,
            "adx": current_adx,
            "price": price,
        }


    def _generate(
        self,
        df: pd.DataFrame,
        symbol: str,
        *,
        higher_timeframe_direction: str | None = None,
    ) -> Optional[Signal]:

        if not self.validate_data(df):
            return None

        trend = self._trend_snapshot(
            df
        )

        if trend is None:
            return None

        current_adx = float(
            trend["adx"]
        )

        current_atr = float(
            trend["atr"]
        )

        price = float(
            trend["price"]
        )

        trend_direction = str(
            trend["direction"]
        )

        trend_ema = float(
            trend["ema"]
        )

        if current_adx < self.minimum_adx:
            return None


        # ----------------------------------------------------
        # Previous channel only.
        # The current candle is excluded to prevent lookahead.
        # ----------------------------------------------------

        channel_high_series = (
            df["high"]
            .shift(1)
            .rolling(
                self.channel_period,
                min_periods=self.channel_period,
            )
            .max()
        )

        channel_low_series = (
            df["low"]
            .shift(1)
            .rolling(
                self.channel_period,
                min_periods=self.channel_period,
            )
            .min()
        )

        channel_high = float(
            channel_high_series.iloc[-1]
        )

        channel_low = float(
            channel_low_series.iloc[-1]
        )

        if (
            pd.isna(channel_high)
            or pd.isna(channel_low)
        ):
            return None


        previous_close = float(
            df["close"].iloc[-2]
        )

        previous_channel_high = float(
            channel_high_series.iloc[-2]
        )

        previous_channel_low = float(
            channel_low_series.iloc[-2]
        )


        broke_up = (
            price > channel_high
            and previous_close
            <= previous_channel_high
        )

        broke_down = (
            price < channel_low
            and previous_close
            >= previous_channel_low
        )


        # ----------------------------------------------------
        # Higher timeframe confirmation.
        # If supplied by our platform adapter, it is mandatory.
        # ----------------------------------------------------

        if (
            higher_timeframe_direction
            is not None
        ):

            if (
                broke_up
                and higher_timeframe_direction
                != "up"
            ):
                broke_up = False

            if (
                broke_down
                and higher_timeframe_direction
                != "down"
            ):
                broke_down = False


        if (
            broke_up
            and trend_direction != "up"
        ):
            broke_up = False

        if (
            broke_down
            and trend_direction != "down"
        ):
            broke_down = False


        if not broke_up and not broke_down:
            return None


        if broke_up:

            breakout_distance = (
                price - channel_high
            )

        else:

            breakout_distance = (
                channel_low - price
            )


        breakout_atr = (
            breakout_distance
            / current_atr
        )


        if (
            breakout_atr
            < self.minimum_breakout_atr
        ):
            return None


        # ----------------------------------------------------
        # Explainable raw strategy score.
        #
        # IMPORTANT:
        # This is NOT the final AI confidence.
        # ----------------------------------------------------

        adx_component = self._clamp(
            (
                current_adx
                - self.minimum_adx
            )
            / 20.0
        )

        breakout_component = self._clamp(
            breakout_atr
            / 0.75
        )

        trend_distance_atr = (
            abs(price - trend_ema)
            / current_atr
        )

        trend_component = self._clamp(
            trend_distance_atr
            / 2.0
        )


        raw_score = (
            0.55
            + (0.15 * adx_component)
            + (0.20 * breakout_component)
            + (0.10 * trend_component)
        )

        raw_score = self._clamp(
            raw_score
        )


        meta = {
            "channel_high": round(
                channel_high,
                8,
            ),

            "channel_low": round(
                channel_low,
                8,
            ),

            "atr": round(
                current_atr,
                8,
            ),

            "adx": round(
                current_adx,
                4,
            ),

            "trend_ema": round(
                trend_ema,
                8,
            ),

            "trend_direction": (
                trend_direction
            ),

            "higher_timeframe_direction": (
                higher_timeframe_direction
            ),

            "breakout_distance": round(
                breakout_distance,
                8,
            ),

            "breakout_atr": round(
                breakout_atr,
                4,
            ),

            "adx_component": round(
                adx_component,
                4,
            ),

            "breakout_component": round(
                breakout_component,
                4,
            ),

            "trend_component": round(
                trend_component,
                4,
            ),
        }


        if broke_up:

            stop_loss = (
                price
                - (
                    self.atr_stop_multiplier
                    * current_atr
                )
            )

            risk_distance = (
                price - stop_loss
            )

            take_profit = (
                price
                + (
                    risk_distance
                    * self.reward_risk
                )
            )

            return Signal(
                direction=Direction.LONG,
                entry_price=price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                strategy_name=self.name,
                setup_reason=(
                    f"{self.channel_period}-bar "
                    "bullish breakout with "
                    "trend, ADX and ATR "
                    "confirmation"
                ),
                raw_score=round(
                    raw_score,
                    4,
                ),
                meta=meta,
            )


        stop_loss = (
            price
            + (
                self.atr_stop_multiplier
                * current_atr
            )
        )

        risk_distance = (
            stop_loss - price
        )

        take_profit = (
            price
            - (
                risk_distance
                * self.reward_risk
            )
        )

        return Signal(
            direction=Direction.SHORT,
            entry_price=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            strategy_name=self.name,
            setup_reason=(
                f"{self.channel_period}-bar "
                "bearish breakout with "
                "trend, ADX and ATR "
                "confirmation"
            ),
            raw_score=round(
                raw_score,
                4,
            ),
            meta=meta,
        )


    def generate_signal(
        self,
        df: pd.DataFrame,
        symbol: str,
    ) -> Optional[Signal]:
        """
        Backward-compatible single-timeframe entry point.

        The platform adapter will use
        generate_signal_with_context() when real
        higher-timeframe candles are available.
        """

        return self._generate(
            df,
            symbol,
        )


    def generate_signal_with_context(
        self,
        df: pd.DataFrame,
        symbol: str,
        *,
        context_candles: dict[
            str,
            pd.DataFrame
        ],
    ) -> Optional[Signal]:
        """
        Multi-timeframe platform entry point.

        Uses the highest available higher-timeframe
        context as directional confirmation.
        """

        timeframe_rank = (
            "D1",
            "H4",
            "H1",
            "M30",
            "M15",
            "M5",
            "M1",
        )

        higher_direction = None

        for timeframe in timeframe_rank:

            context = context_candles.get(
                timeframe
            )

            if context is None:
                continue

            snapshot = self._trend_snapshot(
                context
            )

            if snapshot is None:
                continue

            direction = str(
                snapshot["direction"]
            )

            if direction in (
                "up",
                "down",
            ):
                higher_direction = (
                    direction
                )
                break

        return self._generate(
            df,
            symbol,
            higher_timeframe_direction=(
                higher_direction
            ),
        )
