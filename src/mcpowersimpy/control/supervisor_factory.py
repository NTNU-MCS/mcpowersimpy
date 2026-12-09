"""Built-in EEMS strategies by name (``supervisor.type``).

Since WP5 the strategies are ``EemsStrategy`` classes (``control.eems``); external packages add
strategies through the entry-point group ``mcpowersimpy.strategies`` (``control.eems.plugins``).
``SUPERVISORS`` maps the built-in names to their classes; an entry may also be a supervisor
function ``f(view, settings) -> metrics`` (the WP1 interface; wrapped by ``FunctionStrategy``).

- ``RuleBasedPmsEems``: genset-cap peak shaving and low-load recharge;
- ``AverageFuelStrategicLoadingPms``: strategic loading after Miyazaki et al. (2016);
- ``SocChargePlan``: charging towards a SoC reference through a converter;
- ``GensetPeakShaving`` (WP8): generic genset peak shaving and recharge by BESS converters,
  configured by unit lists (EEMS API 1.1).
"""

from __future__ import annotations

from typing import Any

from mcpowersimpy.control.eems.strategies.baselines import (
    AverageFuelStrategicLoadingPms,
    RuleBasedPmsEems,
    SocChargePlan,
    SupervisorFn,
)
from mcpowersimpy.control.eems.strategies.peak_shaving import GensetPeakShaving

__all__ = ["SUPERVISORS", "SupervisorFn", "get_supervisor"]

SUPERVISORS: dict[str, Any] = {
    "RuleBasedPmsEems": RuleBasedPmsEems,
    "AverageFuelStrategicLoadingPms": AverageFuelStrategicLoadingPms,
    "SocChargePlan": SocChargePlan,
    "GensetPeakShaving": GensetPeakShaving,
}


def get_supervisor(type_name: str) -> Any:
    """Strategy class of a built-in or plugin type (``control.eems.plugins.resolve_strategy``)."""
    from mcpowersimpy.control.eems.plugins import resolve_strategy

    return resolve_strategy(type_name)
