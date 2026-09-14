from .adaptive_multi_timeframe_breakout import AdaptiveMultiTimeframeBreakout
from .base import Direction as Direction
from .base import Signal as Signal
from .base import Strategy as Strategy
from .breakout import VolatilitySqueezeBreakout
from .carry_trade import CarryTrade
from .double_top_bottom import DoubleTopBottomReversal
from .fx_scalper import FxEmaRsiAtrScalper
from .gold_scalp_video import GoldScalpVideoStrategy
from .gold_supply_demand import Gold1SupplyDemand, Gold2ZeroReversal
from .mean_reversion import RsiBollingerMeanReversion
from .momentum import MacdMomentum
from .overreaction_fade import FxOverreactionFade
from .quick_scalp import QuickScalp
from .range_compression import RangeCompressionBreakout
from .smc_hazam import SMCHazamCandle
from .support_resistance import SupportResistanceRejection
from .trend_following import EmaTrendFollowing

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
    GoldScalpVideoStrategy.name: GoldScalpVideoStrategy,
    RangeCompressionBreakout.name: RangeCompressionBreakout,
    DoubleTopBottomReversal.name: DoubleTopBottomReversal,
    FxEmaRsiAtrScalper.name: FxEmaRsiAtrScalper,
    Gold1SupplyDemand.name: Gold1SupplyDemand,
    Gold2ZeroReversal.name: Gold2ZeroReversal,
    SMCHazamCandle.name: SMCHazamCandle,
    QuickScalp.name: QuickScalp,
    CarryTrade.name: CarryTrade,
    FxOverreactionFade.name: FxOverreactionFade,
}


def build_default_strategies() -> list[Strategy]:
    """Instantiate every registered strategy with default parameters."""
    return [cls() for cls in STRATEGY_REGISTRY.values()]
