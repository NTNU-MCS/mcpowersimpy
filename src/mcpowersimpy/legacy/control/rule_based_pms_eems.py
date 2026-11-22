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


def _eta_at(unit: Unit | None, ctx: SimulationContext, p_pu: float) -> float:
    """Return converter efficiency at the requested per-unit power."""
    if unit is None:
        return 1.0
    if hasattr(unit, "eta_at"):
        return max(1.0e-6, min(float(unit.eta_at(ctx, abs(p_pu))), 1.0))
    return max(1.0e-6, min(float(unit.params.get("eta", 0.98)), 1.0))


def _mode_flags(mode: str) -> dict[str, float]:
    m = mode.lower().strip()
    return {
        "mode_transit": 1.0 if m in ("transit", "open_sea", "transit_open_sea") else 0.0,
        "mode_port": 1.0 if m in ("port", "hotel", "harbor") else 0.0,
        "mode_maneuvering": 1.0 if m in ("maneuvering", "manoeuvring") else 0.0,
        "mode_dynamic_positioning": 1.0 if m in ("dp", "dynamic_positioning") else 0.0,
        "mode_peak_shaving": 1.0 if m in ("peak_shaving", "peak-shaving") else 0.0,
    }


def _lvdc_branch_demand_w(
    *,
    base_demand_w_by_bus: dict[str, float],
    inv_eta_assumed: float,
) -> float:
    """Approximate LVDC-side demand required by local LVDC and LVAC loads."""
    lvdc_load_w = max(0.0, float(base_demand_w_by_bus.get("LVDC", 0.0)))
    lvac_load_w = max(0.0, float(base_demand_w_by_bus.get("LVAC", 0.0)))
    inv_eta_assumed = max(1.0e-6, min(float(inv_eta_assumed), 1.0))
    return lvdc_load_w + lvac_load_w / inv_eta_assumed


def _battery_lvdc_output_cap_w(
    *,
    ctx: SimulationContext,
    bess_conv: Unit | None,
    battery: Unit | None,
    base_lvdc_s_va: float,
) -> float:
    """
    Estimate maximum LVDC output available from BESS through its converter.

    This is a supervisory estimate only; the detailed component models and
    dispatch still enforce the actual flow and losses.
    """
    if bess_conv is None or battery is None:
        return 0.0

    bess_conv_pmax_pu = max(0.0, float(bess_conv.params.get("p_max_pu", 1.0)))
    bess_conv_lvdc_cap_w = bess_conv_pmax_pu * max(base_lvdc_s_va, 1.0e-9)

    if hasattr(battery, "available_discharge_bus_w"):
        batt_discharge_ess_w = max(0.0, float(battery.available_discharge_bus_w(ctx)))
    elif battery.bus in ctx.buses:
        batt_pmax_pu = max(0.0, float(battery.params.get("p_max_pu", 0.0)))
        batt_discharge_ess_w = batt_pmax_pu * ctx.buses[battery.bus].base.s_base_va
    else:
        batt_discharge_ess_w = 0.0

    eta_bess_conv = _eta_at(bess_conv, ctx, 0.1)
    batt_to_lvdc_cap_w = eta_bess_conv * batt_discharge_ess_w

    return min(bess_conv_lvdc_cap_w, batt_to_lvdc_cap_w)



def _apply_genset_cap_dab_peak_shaving(
    *,
    ctx: SimulationContext,
    base_demand_w_by_bus: dict[str, float],
    metrics: dict[str, float],
    genset: Unit | None,
    dab: Unit | None,
    bess_conv: Unit | None,
    battery: Unit | None,
    bess_cfg: dict[str, Any],
    dab_cfg: dict[str, Any],
    peak_cfg: dict[str, Any],
    soc: float,
    support_allowed: bool,
    charge_commanded: bool,
) -> str:
    """
    Apply genset-cap peak shaving with a continuous DAB allocation.

    Control idea:
      1. Compute support required to reduce genset-equivalent loading toward a target.
      2. First reduce forward DAB flow, so the BESS supplies more of the LVDC/LVAC branch.
      3. Only if the requested support exceeds the LVDC/LVAC branch demand, use reverse DAB.

    DAB convention:
      p_ref_pu > 0: MVDC -> LVDC
      p_ref_pu < 0: LVDC -> MVDC
    """
    # Defaults for clean plotting/debugging.
    metrics["peak_shaving_enabled"] = 1.0 if bool(peak_cfg.get("enabled", False)) else 0.0
    metrics["peak_shaving_action_none"] = 1.0
    metrics["peak_shaving_action_forward_cap"] = 0.0
    metrics["peak_shaving_action_reverse"] = 0.0
    metrics["peak_shaving_required_support_w"] = 0.0
    metrics["peak_shaving_achieved_support_w"] = 0.0
    metrics["peak_shaving_forward_dab_supply_w"] = 0.0
    metrics["peak_shaving_reverse_lvdc_draw_w"] = 0.0
    metrics["peak_shaving_reverse_mvdc_support_w"] = 0.0

    metrics["reverse_dab_executed"] = 0.0
    metrics["reverse_dab_p_ref_pu"] = 0.0
    metrics["reverse_dab_p_lvdc_draw_w"] = 0.0
    metrics["reverse_dab_p_mvdc_support_w"] = 0.0

    if not bool(peak_cfg.get("enabled", False)):
        metrics["peak_shaving_blocked_by_disabled"] = 1.0
        return "none"
    metrics["peak_shaving_blocked_by_disabled"] = 0.0

    if not support_allowed:
        metrics["peak_shaving_blocked_by_support_allowed"] = 1.0
        return "none"
    metrics["peak_shaving_blocked_by_support_allowed"] = 0.0

    if genset is None or dab is None or bess_conv is None or battery is None:
        metrics["peak_shaving_blocked_by_missing_unit"] = 1.0
        return "none"
    metrics["peak_shaving_blocked_by_missing_unit"] = 0.0

    if charge_commanded and not bool(peak_cfg.get("allow_peak_shaving_while_charging", False)):
        # Avoid charging and peak shaving fighting each other in this simple PMS.
        metrics["peak_shaving_blocked_by_charge"] = 1.0
        return "none"
    metrics["peak_shaving_blocked_by_charge"] = 0.0

    in_bus = str(dab.params.get("in_bus", ""))      # Expected MVDC
    out_bus = str(dab.params.get("out_bus", ""))    # Expected LVDC

    if in_bus not in ctx.buses or out_bus not in ctx.buses:
        metrics["peak_shaving_blocked_by_missing_bus"] = 1.0
        return "none"
    metrics["peak_shaving_blocked_by_missing_bus"] = 0.0

    base_lvdc = ctx.buses[out_bus].base

    genset_base_w = (
        float(ctx.buses[genset.bus].base.s_base_va)
        if genset.bus in ctx.buses
        else 1.0
    )

    total_requested_load_w = sum(
        max(0.0, float(v)) for v in base_demand_w_by_bus.values()
    )
    requested_load_pu = total_requested_load_w / max(genset_base_w, 1.0e-9)

    start_pu = float(peak_cfg.get("genset_start_pu", 0.85))
    target_pu = float(peak_cfg.get("genset_target_pu", 0.82))
    target_pu = min(target_pu, start_pu)

    support_lvdc_first = bool(peak_cfg.get("support_lvdc_first", True))
    allow_reverse_to_mvdc = bool(peak_cfg.get("allow_reverse_to_mvdc", False))

    metrics["peak_shaving_requested_load_pu"] = requested_load_pu
    metrics["peak_shaving_start_pu"] = start_pu
    metrics["peak_shaving_target_pu"] = target_pu
    metrics["peak_shaving_support_lvdc_first"] = 1.0 if support_lvdc_first else 0.0
    metrics["peak_shaving_allow_reverse_to_mvdc"] = 1.0 if allow_reverse_to_mvdc else 0.0

    if requested_load_pu <= start_pu:
        metrics["peak_shaving_blocked_by_load"] = 1.0
        return "none"
    metrics["peak_shaving_blocked_by_load"] = 0.0

    required_support_w = max(
        0.0,
        total_requested_load_w - target_pu * genset_base_w,
    )

    if required_support_w <= 1.0e-9:
        return "none"

    inv_eta = float(peak_cfg.get("lvac_eta_assumed", 0.96))
    branch_w = _lvdc_branch_demand_w(
        base_demand_w_by_bus=base_demand_w_by_bus,
        inv_eta_assumed=inv_eta,
    )

    bess_lvdc_output_cap_w = _battery_lvdc_output_cap_w(
        ctx=ctx,
        bess_conv=bess_conv,
        battery=battery,
        base_lvdc_s_va=base_lvdc.s_base_va,
    )

    metrics["peak_shaving_required_support_w"] = required_support_w
    metrics["peak_shaving_lvdc_branch_demand_w"] = branch_w
    metrics["peak_shaving_bess_lvdc_output_cap_w"] = bess_lvdc_output_cap_w

    # Region 1: Use the BESS to support the LVDC/LVAC branch by reducing forward DAB flow.
    if support_lvdc_first and required_support_w <= branch_w:
        desired_forward_dab_supply_w = max(0.0, branch_w - required_support_w)

        physical_dab_p_max_pu = float(dab.params.get("p_max_pu", 1.0))
        physical_forward_cap_w = max(0.0, physical_dab_p_max_pu) * base_lvdc.s_base_va

        applied_forward_supply_w = min(desired_forward_dab_supply_w, physical_forward_cap_w)

        achieved_support_w = max(0.0, branch_w - applied_forward_supply_w)
        if achieved_support_w > bess_lvdc_output_cap_w:
            achieved_support_w = bess_lvdc_output_cap_w
            applied_forward_supply_w = max(0.0, branch_w - achieved_support_w)

        applied_p_max_pu = applied_forward_supply_w / max(base_lvdc.s_base_va, 1.0e-9)
        dab.params["p_max_pu"] = applied_p_max_pu

        metrics["peak_shaving_action_none"] = 0.0
        metrics["peak_shaving_action_forward_cap"] = 1.0
        metrics["peak_shaving_forward_dab_supply_w"] = applied_forward_supply_w
        metrics["peak_shaving_achieved_support_w"] = achieved_support_w
        metrics["peak_shaving_dab_applied_p_max_pu"] = applied_p_max_pu
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_reverse_support_cap_applied"] = 0.0

        return "forward_cap"

    # Region 2: Required support exceeds LVDC/LVAC branch support.
    # First set the forward DAB cap to zero. Then optionally use reverse DAB.
    if not allow_reverse_to_mvdc:
        achieved_support_w = min(branch_w, bess_lvdc_output_cap_w)
        dab.params["p_max_pu"] = 0.0

        metrics["peak_shaving_action_none"] = 0.0
        metrics["peak_shaving_action_forward_cap"] = 1.0
        metrics["peak_shaving_forward_dab_supply_w"] = 0.0
        metrics["peak_shaving_achieved_support_w"] = achieved_support_w
        metrics["peak_shaving_dab_applied_p_max_pu"] = 0.0
        metrics["peak_shaving_reverse_blocked_by_config"] = 1.0
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_reverse_support_cap_applied"] = 0.0

        return "forward_cap"

    metrics["peak_shaving_reverse_blocked_by_config"] = 0.0

    reverse_soc_min = float(peak_cfg.get("reverse_soc_min", bess_cfg.get("soc_min_support", 0.45)))
    metrics["peak_shaving_reverse_soc_min"] = reverse_soc_min

    if soc <= reverse_soc_min:
        achieved_support_w = min(branch_w, bess_lvdc_output_cap_w)
        dab.params["p_max_pu"] = 0.0

        metrics["peak_shaving_action_none"] = 0.0
        metrics["peak_shaving_action_forward_cap"] = 1.0
        metrics["peak_shaving_forward_dab_supply_w"] = 0.0
        metrics["peak_shaving_achieved_support_w"] = achieved_support_w
        metrics["peak_shaving_dab_applied_p_max_pu"] = 0.0
        metrics["peak_shaving_reverse_blocked_by_soc"] = 1.0
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_reverse_support_cap_applied"] = 0.0

        return "forward_cap"

    metrics["peak_shaving_reverse_blocked_by_soc"] = 0.0

    extra_mvdc_support_w = max(0.0, required_support_w - branch_w)
    reverse_lvdc_headroom_w = max(0.0, bess_lvdc_output_cap_w - branch_w)

    if hasattr(dab, "available_reverse_output_abs_pu"):
        dab_reverse_cap_pu = float(dab.available_reverse_output_abs_pu(ctx))
    else:
        dab_reverse_cap_pu = abs(float(dab.params.get("p_min_pu", 0.0)))

    reverse_max_pu = float(peak_cfg.get("reverse_max_pu", dab_reverse_cap_pu))
    reverse_max_pu = max(0.0, min(reverse_max_pu, dab_reverse_cap_pu))
    dab_lvdc_draw_cap_w = reverse_max_pu * base_lvdc.s_base_va

    eta_dab = _eta_at(dab, ctx, reverse_max_pu)
    requested_lvdc_draw_w = extra_mvdc_support_w / max(eta_dab, 1.0e-6)

    applied_lvdc_draw_w = min(
        requested_lvdc_draw_w,
        dab_lvdc_draw_cap_w,
        reverse_lvdc_headroom_w,
    )

    if applied_lvdc_draw_w <= 1.0e-6:
        achieved_support_w = min(branch_w, bess_lvdc_output_cap_w)
        dab.params["p_max_pu"] = 0.0

        metrics["peak_shaving_action_none"] = 0.0
        metrics["peak_shaving_action_forward_cap"] = 1.0
        metrics["peak_shaving_forward_dab_supply_w"] = 0.0
        metrics["peak_shaving_achieved_support_w"] = achieved_support_w
        metrics["peak_shaving_dab_applied_p_max_pu"] = 0.0
        metrics["peak_shaving_reverse_blocked_by_capacity"] = 1.0
        metrics["peak_shaving_reverse_lvdc_headroom_w"] = reverse_lvdc_headroom_w
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_reverse_support_cap_applied"] = 0.0

        return "forward_cap"

    metrics["peak_shaving_reverse_blocked_by_capacity"] = 0.0

    p_ref_pu = -applied_lvdc_draw_w / max(base_lvdc.s_base_va, 1.0e-9)
    dab.params["manual_setpoint"] = True
    dab.params["p_ref_pu"] = p_ref_pu

    reverse_mvdc_support_w = eta_dab * applied_lvdc_draw_w
    achieved_support_w = min(branch_w, bess_lvdc_output_cap_w) + reverse_mvdc_support_w

    metrics["peak_shaving_action_none"] = 0.0
    metrics["peak_shaving_action_reverse"] = 1.0
    metrics["peak_shaving_forward_dab_supply_w"] = 0.0
    metrics["peak_shaving_reverse_lvdc_draw_w"] = applied_lvdc_draw_w
    metrics["peak_shaving_reverse_mvdc_support_w"] = reverse_mvdc_support_w
    metrics["peak_shaving_achieved_support_w"] = achieved_support_w
    metrics["peak_shaving_dab_applied_p_max_pu"] = float(dab.params.get("p_max_pu", 1.0))

    metrics["reverse_dab_executed"] = 1.0
    metrics["reverse_dab_p_ref_pu"] = p_ref_pu
    metrics["reverse_dab_p_lvdc_draw_w"] = applied_lvdc_draw_w
    metrics["reverse_dab_p_mvdc_support_w"] = reverse_mvdc_support_w
    metrics["reverse_dab_eta_assumed"] = eta_dab
    metrics["peak_shaving_reverse_lvdc_headroom_w"] = reverse_lvdc_headroom_w

    metrics["dab_charge_cap_applied"] = 0.0
    metrics["dab_peak_support_cap_applied"] = 1.0
    metrics["dab_reverse_support_cap_applied"] = 1.0

    return "reverse"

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
      - genset-cap based BESS peak shaving
      - smooth DAB allocation:
            forward DAB cap first,
            reverse DAB only when required support exceeds LVDC/LVAC branch demand
      - optional low-load BESS recharge to move genset toward the preferred SFOC region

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
    # Genset/SFOC target parameters.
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

    peak_cfg = _get(supervisor, "peak_shaving", {}) or {}

    peak_shaving_enabled = bool(
        peak_cfg.get("enabled", bess_cfg.get("peak_support_enabled", True))
    )
    recharge_enabled = bool(bess_cfg.get("recharge_enabled", False))
    load_leveling_enabled = bool(bess_cfg.get("load_leveling_enabled", recharge_enabled))

    metrics["peak_shaving_enabled"] = 1.0 if peak_shaving_enabled else 0.0
    metrics["bess_recharge_enabled"] = 1.0 if recharge_enabled else 0.0
    metrics["genset_load_leveling_enabled"] = 1.0 if load_leveling_enabled else 0.0

    support_allowed = (
        peak_shaving_enabled
        and battery is not None
        and bess_conv is not None
        and soc > soc_min_support
    )
    metrics["bess_support_allowed"] = 1.0 if support_allowed else 0.0

    # ------------------------------------------------------------------
    # DAB configuration.
    # ------------------------------------------------------------------
    dab_cfg = _get(supervisor, "dab", {}) or {}
    relax_cap_when_charging = bool(dab_cfg.get("relax_cap_when_charging", True))
    charge_dab_p_max_pu = float(dab_cfg.get("charge_p_max_pu", 1.0))

    metrics["dab_relax_cap_when_charging"] = 1.0 if relax_cap_when_charging else 0.0
    metrics["dab_charge_p_max_pu"] = charge_dab_p_max_pu

    # ------------------------------------------------------------------
    # Low-load recharge / genset load-leveling.
    #
    # Peak shaving has priority. However, this recharge hook is only active
    # below recharge_below_load_pu, so it should not fight the peak-shaving
    # controller for the usual high-load peaks.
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

    recharge_below_load_pu = float(bess_cfg.get("recharge_below_load_pu", optimal_load_pu))
    p_charge_limit_pu = float(bess_cfg.get("p_charge_max_pu", 0.20))
    k_charge = float(bess_cfg.get("k_charge", 10.0))

    target_genset_load_pu = float(
        bess_cfg.get(
            "target_genset_load_pu",
            min(optimal_load_pu, max_preferred_load_pu),
        )
    )

    requested_load_pu = requested_load_pu_on_genset_base
    target_charge_pu = max(0.0, target_genset_load_pu - requested_load_pu)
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
    # Genset-cap based peak shaving and DAB setpoint allocation.
    # ------------------------------------------------------------------
    peak_shaving_action = _apply_genset_cap_dab_peak_shaving(
        ctx=ctx,
        base_demand_w_by_bus=base_demand_w_by_bus,
        metrics=metrics,
        genset=genset,
        dab=dab,
        bess_conv=bess_conv,
        battery=battery,
        bess_cfg=bess_cfg,
        dab_cfg=dab_cfg,
        peak_cfg=peak_cfg,
        soc=soc,
        support_allowed=support_allowed,
        charge_commanded=charge_commanded,
    )

    # ------------------------------------------------------------------
    # DAB cap fallback.
    #
    # If the genset-cap peak-shaving helper already applied a forward cap or
    # reverse manual setpoint, do not override it here.
    # ------------------------------------------------------------------
    if dab is not None:
        physical_dab_p_max_pu = float(dab.params.get("p_max_pu", 1.0))
        metrics["dab_physical_p_max_pu"] = physical_dab_p_max_pu

        if peak_shaving_action in ("forward_cap", "reverse"):
            applied_dab_p_max_pu = float(metrics.get("peak_shaving_dab_applied_p_max_pu", physical_dab_p_max_pu))

            # The helper already set the appropriate p_max_pu or manual setpoint.
            metrics.setdefault("dab_charge_cap_applied", 0.0)
            metrics.setdefault("dab_peak_support_cap_applied", 1.0)
            metrics.setdefault("dab_reverse_support_cap_applied", 1.0 if peak_shaving_action == "reverse" else 0.0)

        elif charge_commanded and relax_cap_when_charging:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, charge_dab_p_max_pu)
            dab.params["p_max_pu"] = applied_dab_p_max_pu

            metrics["dab_charge_cap_applied"] = 1.0
            metrics["dab_peak_support_cap_applied"] = 0.0
            metrics["dab_reverse_support_cap_applied"] = 0.0

        else:
            applied_dab_p_max_pu = physical_dab_p_max_pu

            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 0.0
            metrics["dab_reverse_support_cap_applied"] = 0.0

        metrics["dab_applied_p_max_pu"] = applied_dab_p_max_pu

    else:
        metrics["dab_physical_p_max_pu"] = 0.0
        metrics["dab_applied_p_max_pu"] = 0.0
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 0.0
        metrics["dab_reverse_support_cap_applied"] = 0.0

    return metrics
