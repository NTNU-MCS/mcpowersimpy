"""Built-in EEMS strategies by name (``supervisor.type``).

The strategies are ``EemsStrategy`` classes (``control.eems``); external packages add strategies
through the entry-point group ``mcpowersimpy.strategies`` (``control.eems.plugins``).
``SUPERVISORS`` maps the built-in names to their classes:

- ``GensetPeakShaving`` (WP8): generic genset peak shaving and recharge by BESS converters,
  configured by unit lists;
- ``SocChargePlan``: charging towards a SoC reference through a converter.
"""

from __future__ import annotations

from mcpowersimpy.control.eems.api import EemsStrategy
from mcpowersimpy.control.eems.strategies.peak_shaving import GensetPeakShaving
from mcpowersimpy.control.eems.strategies.soc_charge import SocChargePlan

__all__ = ["SUPERVISORS", "get_supervisor"]

SUPERVISORS: dict[str, type[EemsStrategy]] = {
    "GensetPeakShaving": GensetPeakShaving,
    "SocChargePlan": SocChargePlan,
}


def get_supervisor(type_name: str) -> type[EemsStrategy]:
    """Strategy class of a built-in or plugin type (``control.eems.plugins.resolve_strategy``)."""
    from mcpowersimpy.control.eems.plugins import resolve_strategy

    return resolve_strategy(type_name)
