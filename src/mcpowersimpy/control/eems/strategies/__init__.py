"""Built-in EEMS strategies: the generic genset peak shaving (WP8) and charging towards a SoC
reference (WP9 port to the EEMS API)."""

from mcpowersimpy.control.eems.strategies.peak_shaving import GensetPeakShaving
from mcpowersimpy.control.eems.strategies.soc_charge import SocChargePlan

__all__ = ["GensetPeakShaving", "SocChargePlan"]
