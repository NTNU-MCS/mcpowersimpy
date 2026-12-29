"""Built-in EEMS strategies: the generic genset peak shaving and charging towards a SoC
reference (on the EEMS API)."""

from mcpowersimpy.control.eems.strategies.peak_shaving import GensetPeakShaving
from mcpowersimpy.control.eems.strategies.soc_charge import SocChargePlan

__all__ = ["GensetPeakShaving", "SocChargePlan"]
