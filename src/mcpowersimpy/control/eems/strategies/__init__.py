"""Built-in EEMS strategies: the baselines (WP5 ports of the v0.1 supervisors) and the generic
genset peak shaving (WP8)."""

from mcpowersimpy.control.eems.strategies.baselines import (
    AverageFuelStrategicLoadingPms,
    FunctionStrategy,
    RuleBasedPmsEems,
    SocChargePlan,
)
from mcpowersimpy.control.eems.strategies.peak_shaving import GensetPeakShaving

__all__ = [
    "AverageFuelStrategicLoadingPms",
    "FunctionStrategy",
    "GensetPeakShaving",
    "RuleBasedPmsEems",
    "SocChargePlan",
]
