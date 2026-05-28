from __future__ import annotations

from typing import Any

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.units import Unit


def _get(cfg: Any, key: str, default: Any = None) -> Any:
    if cfg is None:
        return default
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def _bool(cfg: Any, key: str, default: bool = False) -> bool:
    return bool(_get(cfg, key, default))


def _unit_by_name(units: list[Unit]) -> dict[str, Unit]:
    return {u.name: u for u in units}


def _mode_flags(mode: str) -> dict[str, float]:
    m = mode.lower().strip()
    return {
        "mode_transit": 1.0 if m in ("transit", "open_sea", "transit_open_sea") else 0.0,
        "mode_port": 1.0 if m in ("port", "hotel", "harbor") else 0.0,
        "mode_maneuvering": 1.0 if m in ("maneuvering", "manoeuvring") else 0.0,
        "mode_dynamic_positioning": 1.0 if m in ("dp", "dynamic_positioning") else 0.0,
        "mode_peak_shaving": 1.0 if m in ("peak_shaving", "peak-shaving") else 0.0,
    }


def apply_rule_based_pms_eems(
    ctx: SimulationContext,
    units: list[Unit],
    base_demand_w_by_bus: dict[str, float],
    supervisor: Any,
) -> dict[str, float]:
    """
    Rule-based PMS/EEMS layer for V1.

    V1 behavior:
      - mode-aware logging
      - optional LVDC-side BESS peak support by applying a preferred DAB cap
      - optional low-load BESS recharge hook using the existing dispatch charging logic
      - future-ready reverse-DAB fields are logged but not executed here

    This function modifies unit params for the current step only.
    runtime.py should snapshot and restore unit params around this call.
    """

    metrics: dict[str, float] = {}

    enabled = _bool(supervisor, "enabled", False)
    metrics["enabled"] = 1.0 if enabled else 0.0

    if not enabled:
        return metrics

    sup_type = str(_get(supervisor, "type", "RuleBasedPmsEems"))
    mode = str(_get(supervisor, "mode", "transit"))

    metrics["type_rule_based"] = 1.0 if sup_type.lower() in (
        "rulebasedpmseems",
        "rule_based_pms_eems",
        "rule_based",
    ) else 0.0

    metrics.update(_mode_flags(mode))

    units_cfg = _get(supervisor, "units", {}) or {}

    genset_name = str(units_cfg.get("genset", "genset1"))
    dab_name = str(units_cfg.get("dab", "dab1"))
    bess_conv_name = str(units_cfg.get("bess_converter", "lvdc_ess_conv"))
    battery_name = str(units_cfg.get("battery", "battery_pack"))

    by_name = _unit_by_name(units)

    genset = by_name.get(genset_name)
    dab = by_name.get(dab_name)
    bess_conv = by_name.get(bess_conv_name)
    battery = by_name.get(battery_name)

    total_requested_load_w = sum(max(0.0, float(v)) for v in base_demand_w_by_bus.values())
    metrics["requested_load_w"] = total_requested_load_w

    if genset is not None and genset.bus in ctx.buses:
        genset_base_w = float(ctx.buses[genset.bus].base.s_base_va)
    else:
        genset_base_w = 1.0

    requested_load_pu_on_genset_base = total_requested_load_w / max(genset_base_w, 1.0e-9)
    metrics["requested_load_pu_on_genset_base"] = requested_load_pu_on_genset_base

    # ------------------------------------------------------------------
    # Genset/SFOC target parameters for logging and later policies.
    # ------------------------------------------------------------------
    genset_cfg = _get(supervisor, "genset", {}) or {}
    optimal_load_pu = float(genset_cfg.get("optimal_load_pu", 0.75))
    min_efficient_load_pu = float(genset_cfg.get("min_efficient_load_pu", 0.50))
    max_preferred_load_pu = float(genset_cfg.get("max_preferred_load_pu", 0.85))

    metrics["genset_optimal_load_pu"] = optimal_load_pu
    metrics["genset_min_efficient_load_pu"] = min_efficient_load_pu
    metrics["genset_max_preferred_load_pu"] = max_preferred_load_pu

    # ------------------------------------------------------------------
    # Battery state and limits.
    # ------------------------------------------------------------------
    bess_cfg = _get(supervisor, "bess", {}) or {}

    soc = float(getattr(battery, "soc", 1.0)) if battery is not None else 1.0
    soc_target = float(bess_cfg.get("soc_target", 0.60))
    soc_min_support = float(bess_cfg.get("soc_min_support", 0.30))
    soc_max_charge = float(bess_cfg.get("soc_max_charge", 0.78))

    metrics["battery_soc"] = soc
    metrics["battery_soc_target"] = soc_target
    metrics["battery_soc_min_support"] = soc_min_support
    metrics["battery_soc_max_charge"] = soc_max_charge
    metrics["battery_soc_margin_to_support_min"] = soc - soc_min_support

    # ------------------------------------------------------------------
    # Rule-based LVDC BESS support and genset load-leveling.
    #
    # Two behaviors are supported:
    #   1) Peak support: cap DAB transfer so BESS supports high LVDC load.
    #   2) Load leveling: charge BESS at low load to move genset toward
    #      the preferred SFOC operating region.
    #
    # Reverse DAB support is not executed here; only logged later.
    # ------------------------------------------------------------------

    peak_support_enabled = bool(bess_cfg.get("peak_support_enabled", True))
    recharge_enabled = bool(bess_cfg.get("recharge_enabled", False))
    load_leveling_enabled = bool(bess_cfg.get("load_leveling_enabled", recharge_enabled))

    metrics["bess_peak_support_enabled"] = 1.0 if peak_support_enabled else 0.0
    metrics["bess_recharge_enabled"] = 1.0 if recharge_enabled else 0.0
    metrics["genset_load_leveling_enabled"] = 1.0 if load_leveling_enabled else 0.0

    support_allowed = peak_support_enabled and (soc > soc_min_support)
    metrics["bess_support_allowed"] = 1.0 if support_allowed else 0.0

    dab_cfg = _get(supervisor, "dab", {}) or {}
    preferred_dab_p_max_pu = float(dab_cfg.get("preferred_p_max_pu", 1.0))
    relax_cap_when_charging = bool(dab_cfg.get("relax_cap_when_charging", True))
    charge_dab_p_max_pu = float(dab_cfg.get("charge_p_max_pu", 1.0))

    metrics["dab_preferred_p_max_pu"] = preferred_dab_p_max_pu
    metrics["dab_relax_cap_when_charging"] = 1.0 if relax_cap_when_charging else 0.0
    metrics["dab_charge_p_max_pu"] = charge_dab_p_max_pu

    # ------------------------------------------------------------------
    # Target-based recharge / genset load-leveling.
    # ------------------------------------------------------------------
    charge_commanded = False
    p_charge_max_pu_applied = 0.0

    charge_allowed = (
        recharge_enabled
        and load_leveling_enabled
        and battery is not None
        and bess_conv is not None
        and soc < soc_target
        and soc < soc_max_charge
    )

    recharge_below_load_pu = float(
        bess_cfg.get("recharge_below_load_pu", optimal_load_pu)
    )
    p_charge_limit_pu = float(bess_cfg.get("p_charge_max_pu", 0.20))
    k_charge = float(bess_cfg.get("k_charge", 10.0))

    # Target is normally the best SFOC point, but should not exceed the
    # preferred maximum operating region.
    target_genset_load_pu = float(
        bess_cfg.get(
            "target_genset_load_pu",
            min(optimal_load_pu, max_preferred_load_pu),
        )
    )

    # Estimate how much additional charging power would move the genset
    # toward the target. This is an approximate supervisory estimate before
    # dispatch, so component losses are handled later by the plant models.
    requested_load_pu = requested_load_pu_on_genset_base

    target_charge_pu = max(0.0, target_genset_load_pu - requested_load_pu)

    # Only charge in the low-/medium-load region.
    low_load_for_charge = requested_load_pu < recharge_below_load_pu

    if charge_allowed and low_load_for_charge and target_charge_pu > 0.0:
        p_charge_max_pu_applied = min(p_charge_limit_pu, target_charge_pu)

        if p_charge_max_pu_applied > 1.0e-9:
            battery.params["charge_enable"] = True
            battery.params["charge_via"] = bess_conv.name
            battery.params["soc_ref"] = soc_target
            battery.params["p_charge_max_pu"] = p_charge_max_pu_applied
            battery.params["k_charge"] = k_charge
            charge_commanded = True

    metrics["bess_charge_allowed"] = 1.0 if charge_allowed else 0.0
    metrics["bess_charge_commanded"] = 1.0 if charge_commanded else 0.0
    metrics["bess_charge_p_max_pu_applied"] = p_charge_max_pu_applied
    metrics["genset_target_load_pu"] = target_genset_load_pu
    metrics["genset_target_charge_pu_raw"] = target_charge_pu
    metrics["genset_low_load_for_charge"] = 1.0 if low_load_for_charge else 0.0

    # ------------------------------------------------------------------
    # DAB preferred cap.
    #
    # Important:
    # During charging, the DAB cap should normally be relaxed. Otherwise
    # the supervisor may request BESS charging but prevent enough upstream
    # power from reaching the LVDC bus.
    # ------------------------------------------------------------------
    if dab is not None:
        physical_dab_p_max_pu = float(dab.params.get("p_max_pu", 1.0))
        metrics["dab_physical_p_max_pu"] = physical_dab_p_max_pu

        if charge_commanded and relax_cap_when_charging:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, charge_dab_p_max_pu)
            dab.params["p_max_pu"] = applied_dab_p_max_pu

            metrics["dab_preferred_cap_applied"] = 0.0
            metrics["dab_charge_cap_applied"] = 1.0
            metrics["dab_peak_support_cap_applied"] = 0.0

        elif support_allowed:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, preferred_dab_p_max_pu)
            dab.params["p_max_pu"] = applied_dab_p_max_pu

            metrics["dab_preferred_cap_applied"] = 1.0
            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 1.0

        else:
            applied_dab_p_max_pu = physical_dab_p_max_pu

            metrics["dab_preferred_cap_applied"] = 0.0
            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 0.0

        metrics["dab_applied_p_max_pu"] = applied_dab_p_max_pu

    else:
        metrics["dab_physical_p_max_pu"] = 0.0
        metrics["dab_applied_p_max_pu"] = 0.0
        metrics["dab_preferred_cap_applied"] = 0.0
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 0.0

    # ------------------------------------------------------------------
    # Future reverse-DAB interface.
    # Logged now, not executed in V1 baseline.
    # ------------------------------------------------------------------
    reverse_cfg = _get(supervisor, "reverse_dab", {}) or {}
    allow_reverse_dab = bool(reverse_cfg.get("allow_reverse_dab", False))
    mvdc_bess_support_enabled = bool(reverse_cfg.get("mvdc_bess_support_enabled", False))

    metrics["reverse_dab_allowed"] = 1.0 if allow_reverse_dab else 0.0
    metrics["mvdc_bess_support_enabled"] = 1.0 if mvdc_bess_support_enabled else 0.0
    metrics["reverse_dab_executed"] = 0.0

    return metrics