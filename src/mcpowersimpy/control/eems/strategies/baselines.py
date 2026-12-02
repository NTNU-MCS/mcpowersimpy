"""Baseline strategies (WP5): the v1 supervisor functions as ``EemsStrategy`` classes.

``FunctionStrategy`` adapts a supervisor function ``f(view, settings) -> metrics`` (the WP1
interface, still accepted from plugins): ``step`` calls it with the legacy ``SupervisorView``
(``io.view``) and the settings dict ``config`` plus ``type``, ``units`` and ``enabled``
(``merged_config``), built once per run. The function may keep state in that dict (the
average-fuel strategy does); the dict belongs to the strategy instance.

The baselines call the unchanged functions, so their results are bit-identical to the WP4
engine. Their two measured inputs (``view.soc`` and ``view.demand_w``) pass through the
measurement layer when ``supervisor.observation`` configures noise or latency.

- ``RuleBasedPmsEems``: genset-cap peak shaving and low-load recharge
  (``control.rule_based_pms_eems``);
- ``AverageFuelStrategicLoadingPms``: strategic loading after Miyazaki et al. (2016)
  (``control.average_fuel_strategy``);
- ``SocChargePlan``: charging towards a SoC reference through a converter
  (``control.charging``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from mcpowersimpy.control.average_fuel_strategy import apply_average_fuel_strategic_loading_pms
from mcpowersimpy.control.charging import apply_soc_charge_plan
from mcpowersimpy.control.eems.api import EemsStrategy
from mcpowersimpy.control.interface import SupervisorView, merged_config
from mcpowersimpy.control.rule_based_pms_eems import apply_rule_based_pms_eems

SupervisorFn = Callable[[SupervisorView, dict[str, Any]], Mapping[str, float]]


class FunctionStrategy(EemsStrategy):
    """Strategy around a supervisor function (``fn``); configuration is the raw dict."""

    config_model = None
    fn: ClassVar[SupervisorFn]

    def __init__(self, config: Any, io: Any) -> None:
        super().__init__(config, io)
        self.settings = merged_config(io.spec)

    def step(self, t_s: float) -> Mapping[str, float]:
        return type(self).fn(self.io.view, self.settings)

    @classmethod
    def wrap(cls, fn: SupervisorFn, name: str) -> type[FunctionStrategy]:
        """A ``FunctionStrategy`` subclass calling ``fn``."""
        return type(name, (cls,), {"fn": staticmethod(fn), "__doc__": fn.__doc__})


class RuleBasedPmsEems(FunctionStrategy):
    """Genset-cap peak shaving and low-load recharge (baseline)."""

    fn = staticmethod(apply_rule_based_pms_eems)


class AverageFuelStrategicLoadingPms(FunctionStrategy):
    """Strategic loading after Miyazaki et al. (2016) (baseline)."""

    fn = staticmethod(apply_average_fuel_strategic_loading_pms)


class SocChargePlan(FunctionStrategy):
    """Charging towards a SoC reference through a converter (baseline)."""

    fn = staticmethod(apply_soc_charge_plan)
