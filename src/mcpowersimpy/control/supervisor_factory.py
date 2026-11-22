"""Supervisor types of the v1 engine.

The scenario selects a supervisor by ``supervisor.type``:

- ``RuleBasedPmsEems``: genset-cap peak shaving and low-load recharge
  (``control.rule_based_pms_eems``);
- ``AverageFuelStrategicLoadingPms``: strategic loading after Miyazaki et al. (2016)
  (``control.average_fuel_strategy``);
- ``SocChargePlan``: charging towards a SoC reference through a converter
  (``control.charging``).

A supervisor is a function ``f(view, settings) -> metrics``; it acts only through the commands
of the ``SupervisorView`` and returns float metrics logged as ``supervisor.<name>``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcpowersimpy.control.average_fuel_strategy import apply_average_fuel_strategic_loading_pms
from mcpowersimpy.control.charging import apply_soc_charge_plan
from mcpowersimpy.control.interface import SupervisorView
from mcpowersimpy.control.rule_based_pms_eems import apply_rule_based_pms_eems

SupervisorFn = Callable[[SupervisorView, dict[str, Any]], dict[str, float]]

SUPERVISORS: dict[str, SupervisorFn] = {
    "RuleBasedPmsEems": apply_rule_based_pms_eems,
    "AverageFuelStrategicLoadingPms": apply_average_fuel_strategic_loading_pms,
    "SocChargePlan": apply_soc_charge_plan,
}


def get_supervisor(type_name: str) -> SupervisorFn:
    try:
        return SUPERVISORS[type_name]
    except KeyError:
        raise ValueError(
            f"unknown supervisor type '{type_name}' (known: {sorted(SUPERVISORS)})"
        ) from None
