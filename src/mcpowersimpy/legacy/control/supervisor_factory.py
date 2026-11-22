from __future__ import annotations

from typing import Any

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.units import Unit
from mcpowersimpy.legacy.control.average_fuel_strategy import (
    apply_average_fuel_strategic_loading_pms,
)
from mcpowersimpy.legacy.control.rule_based_pms_eems import apply_rule_based_pms_eems


def _get(cfg: Any, key: str, default: Any = None) -> Any:
    if cfg is None:
        return default
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def apply_supervisor(
    ctx: SimulationContext,
    units: list[Unit],
    base_demand_w_by_bus: dict[str, float],
    supervisor: Any,
) -> dict[str, float]:
    """
    Dispatch to the selected PMS/EEMS strategy.

    This keeps plant models unchanged and lets scenarios choose the supervisor:

      supervisor:
        type: RuleBasedPmsEems

    or:

      supervisor:
        type: AverageFuelStrategicLoadingPms
    """

    if supervisor is None:
        return {"enabled": 0.0}

    enabled = bool(_get(supervisor, "enabled", False))
    if not enabled:
        return {"enabled": 0.0}

    sup_type = str(_get(supervisor, "type", "RuleBasedPmsEems")).lower().strip()
    mode = str(_get(supervisor, "mode", "transit")).lower().strip()

    if sup_type in (
        "averagefuelstrategicloadingpms",
        "average_fuel_strategic_loading_pms",
        "average_fuel_strategy",
        "strategic_loading_pms",
    ) or mode in (
        "average_fuel_strategic_loading",
        "avg_fuel_strategic_loading",
        "strategic_loading",
        "average_fuel",
    ):
        return apply_average_fuel_strategic_loading_pms(
            ctx=ctx,
            units=units,
            base_demand_w_by_bus=base_demand_w_by_bus,
            supervisor=supervisor,
        )

    if sup_type in (
        "rulebasedpmseems",
        "rule_based_pms_eems",
        "rule_based",
    ):
        return apply_rule_based_pms_eems(
            ctx=ctx,
            units=units,
            base_demand_w_by_bus=base_demand_w_by_bus,
            supervisor=supervisor,
        )

    raise ValueError(
        f"Unknown supervisor type/mode: type='{sup_type}', mode='{mode}'"
    )