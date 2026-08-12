from .base import Strategy, Signal, Direction
from .trend_following import EmaTrendFollowing
from .mean_reversion import RsiBollingerMeanReversion
from .breakout import VolatilitySqueezeBreakout
from .momentum import MacdMomentum
from .support_resistance import SupportResistanceRejection
from .adaptive_multi_timeframe_breakout import AdaptiveMultiTimeframeBreakout

# Central registry — add new strategies here and they become available
# to the backtester, the market-condition router, and live trading
# automatically. This is the single extension point for "new strategy".
STRATEGY_REGISTRY: dict[str, type[Strategy]] = {
    EmaTrendFollowing.name: EmaTrendFollowing,
    RsiBollingerMeanReversion.name: RsiBollingerMeanReversion,
    VolatilitySqueezeBreakout.name: VolatilitySqueezeBreakout,
    MacdMomentum.name: MacdMomentum,
    SupportResistanceRejection.name: SupportResistanceRejection,
    AdaptiveMultiTimeframeBreakout.name: AdaptiveMultiTimeframeBreakout,
}


def build_default_strategies() -> list[Strategy]:
    """Instantiate every registered strategy with default parameters."""
    return [cls() for cls in STRATEGY_REGISTRY.values()]
