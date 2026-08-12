"""
Support/Resistance rejection strategy.

Classic institutional price-action approach: trade rejections
(pin-bar / long-wick candles) at previously-tested horizontal levels,
in the direction of the higher-timeframe structure. Uses only past
swing points (see indicators.support_resistance_levels) so there is no
lookahead — the level had to be confirmed by the market before this
bar existed.
"""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.indicators.technical import atr, ema, support_resistance_levels

from .base import Direction, Signal, Strategy


class SupportResistanceRejection(Strategy):
    name = "support_resistance_rejection"
    min_bars_required = 260
    suitable_regimes = ("ranging", "trending")

    def __init__(self, level_window: int = 5, lookback: int = 200,
                 cluster_pct: float = 0.0015, min_touches: int = 2,
                 proximity_pct: float = 0.0012, wick_body_ratio: float = 1.8,
                 trend_filter_period: int = 100, atr_period: int = 14,
                 atr_stop_mult: float = 1.3, reward_risk: float = 2.0):
        self.level_window = level_window
        self.lookback = lookback
        self.cluster_pct = cluster_pct
        self.min_touches = min_touches
        self.proximity_pct = proximity_pct
        self.wick_body_ratio = wick_body_ratio
        self.trend_filter_period = trend_filter_period
        self.atr_period = atr_period
        self.atr_stop_mult = atr_stop_mult
        self.reward_risk = reward_risk

    def _generate(
        self,
        df: pd.DataFrame,
        symbol: str,
        *,
        structure_df: pd.DataFrame,
        structure_timeframe: str,
    ) -> Signal | None:
        if not self.validate_data(df):
            return None

        if len(structure_df) < self.trend_filter_period + self.level_window:
            return None

        # Exclude the last `level_window` bars from level detection so the
        # most recent higher-timeframe swing was confirmed before the M5
        # rejection candle closed.
        levels_data = support_resistance_levels(
            structure_df.iloc[:-self.level_window], window=self.level_window,
            lookback=self.lookback, cluster_pct=self.cluster_pct,
        )
        levels = [
            level
            for level in levels_data["levels"]
            if level["touches"] >= self.min_touches
        ]
        if not levels:
            return None

        last = df.iloc[-1]
        price = last["close"]
        body = abs(last["close"] - last["open"])
        upper_wick = last["high"] - max(last["close"], last["open"])
        lower_wick = min(last["close"], last["open"]) - last["low"]
        cur_atr = atr(df, self.atr_period).iloc[-1]
        trend_ema = ema(
            structure_df["close"], self.trend_filter_period
        ).iloc[-1]
        if cur_atr <= 0 or pd.isna(cur_atr) or pd.isna(trend_ema):
            return None

        nearest = min(
            levels,
            key=lambda level: abs(level["price"] - price),
        )
        distance_pct = abs(nearest["price"] - price) / price
        if distance_pct > self.proximity_pct:
            return None

        meta = {
            "level": round(float(nearest["price"]), 6),
            "level_touches": nearest["touches"],
            "trend_ema": round(float(trend_ema), 6),
            "atr": round(float(cur_atr), 6),
            "structure_timeframe": structure_timeframe,
        }

        # Bullish rejection: long lower wick at/below a support level,
        # while price sits above the longer-term trend EMA (don't fight
        # the higher-timeframe trend).
        bullish_rejection = (
            lower_wick > body * self.wick_body_ratio
            and price >= nearest["price"]
            and price > trend_ema
        )
        if bullish_rejection:
            sl = min(last["low"], nearest["price"]) - 0.3 * cur_atr
            risk = price - sl
            tp = price + risk * self.reward_risk
            score = min(1.0, 0.4 + 0.15 * nearest["touches"])
            return Signal(
                Direction.LONG,
                price,
                sl,
                tp,
                self.name,
                "Bullish rejection wick at support "
                f"({nearest['touches']} touches), above trend EMA",
                raw_score=min(score, 1.0),
                meta=meta,
            )

        bearish_rejection = (
            upper_wick > body * self.wick_body_ratio
            and price <= nearest["price"]
            and price < trend_ema
        )
        if bearish_rejection:
            sl = max(last["high"], nearest["price"]) + 0.3 * cur_atr
            risk = sl - price
            tp = price - risk * self.reward_risk
            score = min(1.0, 0.4 + 0.15 * nearest["touches"])
            return Signal(
                Direction.SHORT,
                price,
                sl,
                tp,
                self.name,
                "Bearish rejection wick at resistance "
                f"({nearest['touches']} touches), below trend EMA",
                raw_score=min(score, 1.0),
                meta=meta,
            )

        return None

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Signal | None:
        return self._generate(
            df,
            symbol,
            structure_df=df,
            structure_timeframe="PRIMARY",
        )

    def generate_signal_with_context(
        self,
        df: pd.DataFrame,
        symbol: str,
        *,
        context_candles: dict[str, pd.DataFrame],
    ) -> Signal | None:
        h1_context = next(
            (
                candles
                for timeframe, candles in context_candles.items()
                if timeframe.upper() == "H1"
            ),
            None,
        )
        if h1_context is None:
            return None

        return self._generate(
            df,
            symbol,
            structure_df=h1_context,
            structure_timeframe="H1",
        )
