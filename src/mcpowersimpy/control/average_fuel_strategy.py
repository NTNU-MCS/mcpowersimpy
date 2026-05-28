# Reference: M. R. Miyazaki, A. J. Sørensen and B. J. Vartdal,
# "Reduction of Fuel Consumption on Hybrid Marine Power Plants by Strategic
# Loading With Energy Storage Devices," IEEE Power and Energy Technology
# Systems Journal, 2016.
#
# This module implements a paper-faithful strategic-loading PMS/EEMS rule for
# mcpowersimpy. The implementation follows the paper's core idea:
#   - derive the generator Fuel Oil Consumption (FOC) curve from SFOC,
#   - select charging/discharging generator setpoints PC and PD such that
#       PC > PL > PD,
#   - minimize the weighted average fuel consumption from Eq. (5),
#   - execute an energy-balanced HIGH/LOW charge-discharge cycle,
#   - keep peak support and terminal SoC recovery as optional supervisory layers.
#
# Practical note for the current DeWaTra SST topology:
#   The BESS can mainly support the LVDC/LVAC branch. Therefore discharge power
#   is capped by the supportable LVDC/LVAC branch unless reverse-DAB support is
#   added later. Charging is allowed through the DAB/BESS path.

from __future__ import annotations

from typing import Any

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.units import Unit


# -----------------------------------------------------------------------------
# Generic helpers
# -----------------------------------------------------------------------------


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


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _mode_flags(mode: str) -> dict[str, float]:
    m = mode.lower().strip()
    return {
        "mode_average_fuel_strategic_loading": 1.0
        if m in (
            "average_fuel_strategic_loading",
            "avg_fuel_strategic_loading",
            "strategic_loading",
            "average_fuel",
        )
        else 0.0,
        "mode_transit": 1.0 if m in ("transit", "open_sea", "transit_open_sea") else 0.0,
        "mode_port": 1.0 if m in ("port", "hotel", "harbor") else 0.0,
        "mode_maneuvering": 1.0 if m in ("maneuvering", "manoeuvring") else 0.0,
        "mode_dynamic_positioning": 1.0 if m in ("dp", "dynamic_positioning") else 0.0,
        "mode_peak_shaving": 1.0 if m in ("peak_shaving", "peak-shaving") else 0.0,
    }


def _get_strategy_state(supervisor: Any) -> dict[str, Any]:
    """Store mutable PMS state inside the scenario supervisor dict."""
    if isinstance(supervisor, dict):
        return supervisor.setdefault("_paper_strategic_loading_state", {})

    state = getattr(supervisor, "_paper_strategic_loading_state", None)
    if state is None:
        state = {}
        setattr(supervisor, "_paper_strategic_loading_state", state)
    return state


def _reset_state(state: dict[str, Any], reason: str = "inactive") -> None:
    state.clear()
    state.update(
        {
            "active": False,
            "phase": "inactive",
            "reason": reason,
            "progress_kwh": 0.0,
            "target_kwh": 0.0,
        }
    )


# -----------------------------------------------------------------------------
# FOC and strategic-loading optimization
# -----------------------------------------------------------------------------


def _fuel_rate_kg_h(
    genset: Unit | None,
    genset_base_w: float,
    p_load_pu_on_genset_base: float,
) -> float:
    """
    Estimate generator fuel-rate FOC [kg/h].

    FOC(P) = SFOC(P) * P / 1000,

    where SFOC is [g/kWh] and P is [kW]. The final fuel consumption in the
    simulation is still computed by the plant model; this function is only used
    by the PMS optimizer.
    """
    if genset is None:
        return 0.0

    p_load_pu_on_genset_base = max(0.0, float(p_load_pu_on_genset_base))
    p_w = p_load_pu_on_genset_base * max(float(genset_base_w), 1.0e-9)
    p_kw = p_w / 1000.0

    s_rating_va = float(genset.params.get("s_rating_va", genset_base_w))
    load_on_rating = p_w / max(s_rating_va, 1.0e-9)

    sfoc_model = getattr(genset, "_sfoc", None)
    if sfoc_model is None:
        sfoc_g_per_kwh = float(genset.params.get("sfoc_g_per_kwh", 200.0))
    else:
        sfoc_g_per_kwh = float(
            sfoc_model.sfoc_g_per_kwh(
                load_pu=load_on_rating,
                power_kw=p_kw,
            )
        )

    return max(0.0, sfoc_g_per_kwh * p_kw / 1000.0)


def _linspace(lo: float, hi: float, n: int) -> list[float]:
    if n <= 1:
        return [0.5 * (lo + hi)]
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def _evaluate_paper_candidate(
    *,
    genset: Unit,
    genset_base_w: float,
    p_l_pu: float,
    p_c_pu: float,
    p_d_pu: float,
    eta_c: float,
    eta_d: float,
) -> dict[str, float] | None:
    """
    Evaluate one strategic-loading candidate using Miyazaki et al. Eq. (5).

    Symbols:
      PL = mean load
      PC = generator power while charging the ESD
      PD = generator power while discharging the ESD
      DeltaC = PC - PL
      DeltaD = PL - PD
      eta = etaC * etaD

    F = (FOC(PC) * DeltaD + FOC(PD) * DeltaC * eta) /
        (DeltaD + DeltaC * eta)
    """
    if not (p_c_pu > p_l_pu > p_d_pu):
        return None

    delta_c = p_c_pu - p_l_pu
    delta_d = p_l_pu - p_d_pu
    if delta_c <= 0.0 or delta_d <= 0.0:
        return None

    eta_c = _clamp(eta_c, 1.0e-3, 1.0)
    eta_d = _clamp(eta_d, 1.0e-3, 1.0)
    eta = eta_c * eta_d

    foc_direct = _fuel_rate_kg_h(genset, genset_base_w, p_l_pu)
    foc_c = _fuel_rate_kg_h(genset, genset_base_w, p_c_pu)
    foc_d = _fuel_rate_kg_h(genset, genset_base_w, p_d_pu)

    den = delta_d + delta_c * eta
    if den <= 1.0e-12 or foc_direct <= 1.0e-12:
        return None

    # Eq. (5)
    foc_avg = (foc_c * delta_d + foc_d * delta_c * eta) / den
    saving_pct = 100.0 * (foc_direct - foc_avg) / foc_direct

    # Charge time fraction from Eq. (3)
    alpha_c = delta_d / den
    alpha_d = 1.0 - alpha_c

    return {
        "p_l_pu": p_l_pu,
        "p_c_pu": p_c_pu,
        "p_d_pu": p_d_pu,
        "delta_c_pu": delta_c,
        "delta_d_pu": delta_d,
        "eta_c": eta_c,
        "eta_d": eta_d,
        "eta_roundtrip": eta,
        "alpha_c": alpha_c,
        "alpha_d": alpha_d,
        "foc_direct_kg_h": foc_direct,
        "foc_c_kg_h": foc_c,
        "foc_d_kg_h": foc_d,
        "foc_avg_kg_h": foc_avg,
        "saving_pct": saving_pct,
    }


def _select_paper_strategic_pair(
    *,
    genset: Unit,
    genset_base_w: float,
    p_l_pu: float,
    p_charge_cap_pu: float,
    p_discharge_cap_pu: float,
    p_c_min_pu: float,
    p_c_max_pu: float,
    p_d_min_pu: float,
    p_d_max_pu: float,
    eta_c: float,
    eta_d: float,
    candidate_count: int,
    min_expected_saving_pct: float,
    min_charge_delta_pu: float,
    min_discharge_delta_pu: float,
    min_alpha_c: float,
    max_alpha_c: float,
) -> dict[str, float] | None:
    """
    Linear-grid version of the paper's numerical solution.

    The paper notes that with linear interpolation the optimum is found by
    inspecting candidate PC and PD points. Here we use a bounded grid because
    the current genset model exposes SFOC through an interpolating object rather
    than exposing the raw sample points to the supervisor.
    """
    if p_charge_cap_pu <= 1.0e-9 or p_discharge_cap_pu <= 1.0e-9:
        return None

    candidate_count = max(3, int(candidate_count))
    min_alpha_c = _clamp(min_alpha_c, 0.0, 1.0)
    max_alpha_c = _clamp(max_alpha_c, min_alpha_c, 1.0)

    # PC bounds: PC > PL and charging surplus <= charge capability.
    pc_lo = max(p_c_min_pu, p_l_pu + max(1.0e-6, min_charge_delta_pu))
    pc_hi = min(p_c_max_pu, p_l_pu + p_charge_cap_pu)

    # PD bounds: PD < PL and discharge deficit <= discharge capability.
    pd_lo = max(p_d_min_pu, p_l_pu - p_discharge_cap_pu)
    pd_hi = min(p_d_max_pu, p_l_pu - max(1.0e-6, min_discharge_delta_pu))

    if pc_hi <= pc_lo or pd_hi <= pd_lo:
        return None

    best: dict[str, float] | None = None
    for p_c in _linspace(pc_lo, pc_hi, candidate_count):
        for p_d in _linspace(pd_lo, pd_hi, candidate_count):
            result = _evaluate_paper_candidate(
                genset=genset,
                genset_base_w=genset_base_w,
                p_l_pu=p_l_pu,
                p_c_pu=p_c,
                p_d_pu=p_d,
                eta_c=eta_c,
                eta_d=eta_d,
            )
            if result is None:
                continue

            if result["saving_pct"] < min_expected_saving_pct:
                continue
            if result["alpha_c"] < min_alpha_c or result["alpha_c"] > max_alpha_c:
                continue

            if best is None or result["foc_avg_kg_h"] < best["foc_avg_kg_h"]:
                best = result

    return best


def _start_cycle(
    *,
    state: dict[str, Any],
    plan: dict[str, float],
    phase: str,
    cycle_period_s: float,
    genset_base_w: float,
    t_s: float,
) -> None:
    """Start an energy-balanced charge/discharge cycle from a paper plan."""
    cycle_period_s = max(1.0, float(cycle_period_s))
    alpha_c = _clamp(float(plan["alpha_c"]), 0.0, 1.0)

    tau_c_h = alpha_c * cycle_period_s / 3600.0
    tau_d_h = (1.0 - alpha_c) * cycle_period_s / 3600.0

    pbase_kw = genset_base_w / 1000.0
    delta_c = float(plan["delta_c_pu"])
    delta_d = float(plan["delta_d_pu"])
    eta_c = float(plan["eta_c"])
    eta_d = float(plan["eta_d"])

    # Stored energy and delivered energy, following Eq. (2) and Eq. (3).
    e_charge_target_kwh = delta_c * pbase_kw * tau_c_h * eta_c
    e_discharge_target_kwh = delta_d * pbase_kw * tau_d_h / max(eta_d, 1.0e-9)

    state.clear()
    state.update(
        {
            "active": True,
            "phase": phase,
            "t_start_s": float(t_s),
            "progress_kwh": 0.0,
            "cycle_period_s": cycle_period_s,
            "e_charge_target_kwh": max(1.0e-9, e_charge_target_kwh),
            "e_discharge_target_kwh": max(1.0e-9, e_discharge_target_kwh),
            **plan,
        }
    )


def _switch_phase(state: dict[str, Any], new_phase: str, t_s: float) -> None:
    state["phase"] = new_phase
    state["progress_kwh"] = 0.0
    state["t_phase_start_s"] = float(t_s)


def _update_load_mean(
    *,
    state: dict[str, Any],
    p_now_pu: float,
    dt_s: float,
    tau_s: float,
) -> float:
    """EMA approximation of the paper's mean load PL over a cycle."""
    if tau_s <= 1.0e-9:
        state["p_l_mean_pu"] = float(p_now_pu)
        return float(p_now_pu)

    old = float(state.get("p_l_mean_pu", p_now_pu))
    a = _clamp(dt_s / max(tau_s, dt_s, 1.0e-9), 0.0, 1.0)
    new = old + a * (float(p_now_pu) - old)
    state["p_l_mean_pu"] = new
    return new


# -----------------------------------------------------------------------------
# Main PMS hook
# -----------------------------------------------------------------------------


def apply_average_fuel_strategic_loading_pms(
    ctx: SimulationContext,
    units: list[Unit],
    base_demand_w_by_bus: dict[str, float],
    supervisor: Any,
) -> dict[str, float]:
    """
    Paper-based average-fuel strategic-loading PMS.

    The function modifies unit.params for the current step only. The runtime
    snapshots/restores params around the supervisor call.
    """

    metrics: dict[str, float] = {}

    enabled = _bool(supervisor, "enabled", False)
    metrics["enabled"] = 1.0 if enabled else 0.0
    if not enabled:
        return metrics

    sup_type = str(_get(supervisor, "type", "AverageFuelStrategicLoadingPms"))
    mode = str(_get(supervisor, "mode", "average_fuel_strategic_loading"))

    metrics["type_average_fuel_strategic_loading"] = 1.0
    metrics["supervisor_type_is_rule_based"] = 0.0
    metrics["supervisor_type"] = 1.0 if sup_type else 1.0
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

    requested_load_pu = total_requested_load_w / max(genset_base_w, 1.0e-9)
    metrics["requested_load_pu_on_genset_base"] = requested_load_pu

    bess_cfg = _get(supervisor, "bess", {}) or {}
    avg_cfg = _get(supervisor, "average_fuel_strategy", {}) or {}
    dab_cfg = _get(supervisor, "dab", {}) or {}

    strategy_enabled = bool(avg_cfg.get("enabled", True))
    metrics["average_fuel_strategy_enabled"] = 1.0 if strategy_enabled else 0.0

    state = _get_strategy_state(supervisor)
    dt_s = float(ctx.dt_s or 0.0)
    t_s = float(ctx.t_s or 0.0)

    # BESS state and limits.
    soc = float(getattr(battery, "soc", 1.0)) if battery is not None else 1.0
    soc_target = float(bess_cfg.get("soc_target", 0.50))
    soc_min_support = float(bess_cfg.get("soc_min_support", 0.45))
    soc_max_charge = float(bess_cfg.get("soc_max_charge", 0.62))

    peak_support_enabled = bool(bess_cfg.get("peak_support_enabled", True))
    recharge_enabled = bool(bess_cfg.get("recharge_enabled", True))
    load_leveling_enabled = bool(bess_cfg.get("load_leveling_enabled", True))

    metrics["battery_soc"] = soc
    metrics["battery_soc_target"] = soc_target
    metrics["battery_soc_min_support"] = soc_min_support
    metrics["battery_soc_max_charge"] = soc_max_charge
    metrics["bess_peak_support_enabled"] = 1.0 if peak_support_enabled else 0.0
    metrics["bess_recharge_enabled"] = 1.0 if recharge_enabled else 0.0
    metrics["genset_load_leveling_enabled"] = 1.0 if load_leveling_enabled else 0.0

    charge_allowed = (
        recharge_enabled
        and load_leveling_enabled
        and battery is not None
        and bess_conv is not None
        and soc < soc_max_charge
    )

    # Strategy settings.
    eta_c = _clamp(float(avg_cfg.get("eta_charge", 0.93)), 1.0e-3, 1.0)
    eta_d = _clamp(float(avg_cfg.get("eta_discharge", 0.93)), 1.0e-3, 1.0)
    eta_roundtrip = _clamp(float(avg_cfg.get("eta_bess_roundtrip", eta_c * eta_d)), 1.0e-3, 1.0)
    # If only eta_bess_roundtrip is given, split it approximately.
    if "eta_charge" not in avg_cfg and "eta_discharge" not in avg_cfg:
        eta_c = eta_roundtrip ** 0.5
        eta_d = eta_roundtrip ** 0.5

    cycle_period_s = max(1.0, float(avg_cfg.get("cycle_period_s", 300.0)))
    candidate_count = max(3, int(avg_cfg.get("candidate_count", 31)))
    min_expected_saving_pct = float(avg_cfg.get("min_expected_saving_pct", 0.1))

    p_c_min_pu = float(avg_cfg.get("p_c_min_pu", avg_cfg.get("p_high_min_pu", 0.65)))
    p_c_max_pu = float(avg_cfg.get("p_c_max_pu", avg_cfg.get("p_high_max_pu", 0.82)))
    p_d_min_pu = float(avg_cfg.get("p_d_min_pu", avg_cfg.get("p_low_min_pu", 0.20)))
    p_d_max_pu = float(avg_cfg.get("p_d_max_pu", avg_cfg.get("p_low_max_pu", 0.60)))

    p_charge_max_pu = max(0.0, float(avg_cfg.get("p_charge_max_pu", 0.08)))
    p_discharge_max_pu = max(0.0, float(avg_cfg.get("p_discharge_max_pu", 0.05)))

    min_charge_delta_pu = max(0.0, float(avg_cfg.get("min_charge_delta_pu", 0.01)))
    min_discharge_delta_pu = max(0.0, float(avg_cfg.get("min_discharge_delta_pu", 0.01)))
    min_alpha_c = _clamp(float(avg_cfg.get("min_alpha_high_fraction", 0.05)), 0.0, 1.0)
    max_alpha_c = _clamp(float(avg_cfg.get("max_alpha_high_fraction", 0.90)), min_alpha_c, 1.0)

    strategic_soc_lower = float(avg_cfg.get("strategic_soc_lower", soc_min_support))
    strategic_soc_upper = float(avg_cfg.get("strategic_soc_upper", soc_target + 0.005))
    peak_support_soc_min = float(avg_cfg.get("peak_support_soc_min", soc_min_support))
    fallback_peak_support_enabled = bool(avg_cfg.get("fallback_peak_support_enabled", True))

    mean_load_tau_s = float(avg_cfg.get("mean_load_tau_s", 0.0))
    p_l_mean_pu = _update_load_mean(
        state=state,
        p_now_pu=requested_load_pu,
        dt_s=max(dt_s, 1.0),
        tau_s=mean_load_tau_s,
    )

    # SoC recovery / terminal correction.
    soc_recovery_enabled = bool(avg_cfg.get("soc_recovery_enabled", True))
    soc_recovery_deadband = float(avg_cfg.get("soc_recovery_deadband", 0.01))
    recharge_below_load_pu = float(avg_cfg.get("recharge_below_load_pu", 0.62))
    recovery_target_genset_load_pu = float(avg_cfg.get("recovery_target_genset_load_pu", 0.65))

    terminal_soc_correction_enabled = bool(avg_cfg.get("terminal_soc_correction_enabled", False))
    mission_duration_s = float(avg_cfg.get("mission_duration_s", 0.0))
    terminal_recovery_window_s = float(avg_cfg.get("terminal_recovery_window_s", 1200.0))
    terminal_soc_target = float(avg_cfg.get("terminal_soc_target", soc_target))
    terminal_soc_deadband = float(avg_cfg.get("terminal_soc_deadband", 0.008))
    in_terminal_window = (
        terminal_soc_correction_enabled
        and mission_duration_s > 0.0
        and t_s >= mission_duration_s - terminal_recovery_window_s
    )

    preferred_dab_p_max_pu = float(dab_cfg.get("preferred_p_max_pu", 1.0))
    relax_cap_when_charging = bool(dab_cfg.get("relax_cap_when_charging", True))
    charge_dab_p_max_pu = float(dab_cfg.get("charge_p_max_pu", 1.0))

    metrics.update(
        {
            "paper_eta_charge": eta_c,
            "paper_eta_discharge": eta_d,
            "paper_eta_roundtrip": eta_c * eta_d,
            "paper_cycle_period_s": cycle_period_s,
            "paper_candidate_count": float(candidate_count),
            "paper_min_expected_saving_pct": min_expected_saving_pct,
            "paper_p_l_mean_pu": p_l_mean_pu,
            "paper_p_c_min_pu": p_c_min_pu,
            "paper_p_c_max_pu": p_c_max_pu,
            "paper_p_d_min_pu": p_d_min_pu,
            "paper_p_d_max_pu": p_d_max_pu,
            "paper_p_charge_max_pu": p_charge_max_pu,
            "paper_p_discharge_max_pu": p_discharge_max_pu,
            "paper_min_charge_delta_pu": min_charge_delta_pu,
            "paper_min_discharge_delta_pu": min_discharge_delta_pu,
            "paper_min_alpha_high_fraction": min_alpha_c,
            "paper_max_alpha_high_fraction": max_alpha_c,
            "paper_strategic_soc_lower": strategic_soc_lower,
            "paper_strategic_soc_upper": strategic_soc_upper,
            "avg_fuel_soc_recovery_enabled": 1.0 if soc_recovery_enabled else 0.0,
            "avg_fuel_terminal_soc_correction_enabled": 1.0 if terminal_soc_correction_enabled else 0.0,
            "avg_fuel_in_terminal_window": 1.0 if in_terminal_window else 0.0,
            "avg_fuel_peak_support_soc_min": peak_support_soc_min,
            "avg_fuel_fallback_peak_support_enabled": 1.0 if fallback_peak_support_enabled else 0.0,
            "dab_preferred_p_max_pu": preferred_dab_p_max_pu,
            "dab_relax_cap_when_charging": 1.0 if relax_cap_when_charging else 0.0,
            "dab_charge_p_max_pu": charge_dab_p_max_pu,
        }
    )

    # Branch-aware BESS capabilities.
    inv_eta_assumed = _clamp(float(avg_cfg.get("lvac_inverter_eta_assumed", 0.96)), 1.0e-3, 1.0)
    lvac_load_w = max(0.0, float(base_demand_w_by_bus.get("LVAC", 0.0)))
    lvdc_load_w = max(0.0, float(base_demand_w_by_bus.get("LVDC", 0.0)))
    supportable_branch_w = lvdc_load_w + lvac_load_w / inv_eta_assumed
    supportable_branch_pu = supportable_branch_w / max(genset_base_w, 1.0e-9)

    if hasattr(battery, "available_discharge_bus_w"):
        batt_discharge_cap_pu = float(battery.available_discharge_bus_w(ctx)) / max(genset_base_w, 1.0e-9)
    else:
        batt_discharge_cap_pu = p_discharge_max_pu

    if hasattr(battery, "available_charge_bus_w"):
        batt_charge_cap_pu = float(battery.available_charge_bus_w(ctx)) / max(genset_base_w, 1.0e-9)
    else:
        batt_charge_cap_pu = p_charge_max_pu

    strategic_charge_allowed = charge_allowed and soc < strategic_soc_upper
    strategic_support_allowed = (
        peak_support_enabled
        and battery is not None
        and bess_conv is not None
        and soc > strategic_soc_lower
    )
    peak_support_allowed = (
        peak_support_enabled
        and fallback_peak_support_enabled
        and battery is not None
        and bess_conv is not None
        and soc > peak_support_soc_min
    )

    p_charge_cap_pu = (
        min(p_charge_max_pu, max(0.0, batt_charge_cap_pu))
        if strategic_charge_allowed
        else 0.0
    )
    p_discharge_cap_pu = (
        min(
            p_discharge_max_pu,
            max(0.0, batt_discharge_cap_pu),
            max(0.0, supportable_branch_pu),
        )
        if strategic_support_allowed
        else 0.0
    )
    p_recovery_charge_cap_pu = (
        min(p_charge_max_pu, max(0.0, batt_charge_cap_pu))
        if charge_allowed
        else 0.0
    )

    metrics.update(
        {
            "avg_fuel_supportable_branch_w": supportable_branch_w,
            "avg_fuel_supportable_branch_pu": supportable_branch_pu,
            "avg_fuel_charge_cap_pu": p_charge_cap_pu,
            "avg_fuel_discharge_cap_pu": p_discharge_cap_pu,
            "avg_fuel_recovery_charge_cap_pu": p_recovery_charge_cap_pu,
            "bess_charge_allowed": 1.0 if charge_allowed else 0.0,
            "bess_strategic_charge_allowed": 1.0 if strategic_charge_allowed else 0.0,
            "avg_fuel_strategic_support_allowed": 1.0 if strategic_support_allowed else 0.0,
            "avg_fuel_peak_support_allowed": 1.0 if peak_support_allowed else 0.0,
        }
    )

    # Default command outputs.
    charge_commanded = False
    p_charge_max_pu_applied = 0.0
    strategic_dab_cap_override_pu: float | None = None

    strategic_selected = False
    phase_high = False
    phase_low = False
    cycle_started = False
    phase_switched = False
    cycle_completed = False
    force_soc_recovery = False
    recovery_reason_code = 0.0

    p_c_pu = 0.0
    p_d_pu = 0.0
    p_l_pu = p_l_mean_pu
    foc_direct = _fuel_rate_kg_h(genset, genset_base_w, p_l_mean_pu) if genset is not None else 0.0
    foc_avg = foc_direct
    saving_pct = 0.0
    alpha_c = 0.0
    progress_kwh = 0.0
    target_kwh = 0.0

    if not strategy_enabled or genset is None or battery is None or bess_conv is None:
        _reset_state(state, reason="strategy_disabled_or_missing_unit")
    else:
        # Terminal/SoC recovery has priority only when below target. It does not
        # replace the paper-based strategic cycle when SoC is already in-band.
        if (
            soc_recovery_enabled
            and charge_allowed
            and requested_load_pu < recharge_below_load_pu
            and soc < soc_target - soc_recovery_deadband
        ):
            force_soc_recovery = True
            recovery_reason_code = 1.0

        if (
            in_terminal_window
            and charge_allowed
            and requested_load_pu < recharge_below_load_pu
            and soc < terminal_soc_target - terminal_soc_deadband
        ):
            force_soc_recovery = True
            recovery_reason_code = 2.0

        if force_soc_recovery:
            _reset_state(state, reason="soc_recovery")
            target_charge_pu = max(0.0, recovery_target_genset_load_pu - requested_load_pu)
            p_charge_max_pu_applied = min(target_charge_pu, p_recovery_charge_cap_pu)
            if p_charge_max_pu_applied > 1.0e-9:
                battery.params["charge_enable"] = True
                battery.params["charge_via"] = bess_conv.name
                battery.params["soc_ref"] = terminal_soc_target if in_terminal_window else soc_target
                battery.params["p_charge_max_pu"] = p_charge_max_pu_applied
                battery.params["k_charge"] = float(avg_cfg.get("k_charge", 10.0))
                charge_commanded = True
        else:
            # Start a new paper-based plan if there is no active cycle.
            if not bool(state.get("active", False)):
                plan = _select_paper_strategic_pair(
                    genset=genset,
                    genset_base_w=genset_base_w,
                    p_l_pu=p_l_mean_pu,
                    p_charge_cap_pu=p_charge_cap_pu,
                    p_discharge_cap_pu=p_discharge_cap_pu,
                    p_c_min_pu=p_c_min_pu,
                    p_c_max_pu=p_c_max_pu,
                    p_d_min_pu=p_d_min_pu,
                    p_d_max_pu=p_d_max_pu,
                    eta_c=eta_c,
                    eta_d=eta_d,
                    candidate_count=candidate_count,
                    min_expected_saving_pct=min_expected_saving_pct,
                    min_charge_delta_pu=min_charge_delta_pu,
                    min_discharge_delta_pu=min_discharge_delta_pu,
                    min_alpha_c=min_alpha_c,
                    max_alpha_c=max_alpha_c,
                )

                if plan is None:
                    _reset_state(state, reason="no_beneficial_paper_pair")
                else:
                    # If SoC is high, use stored energy first. Otherwise start by charging.
                    initial_phase = "low" if soc > soc_target + 0.002 else "high"
                    if initial_phase == "high" and not strategic_charge_allowed:
                        initial_phase = "low"
                    if initial_phase == "low" and not strategic_support_allowed:
                        initial_phase = "high"

                    if initial_phase == "high" and not strategic_charge_allowed:
                        _reset_state(state, reason="no_feasible_initial_high")
                    elif initial_phase == "low" and not strategic_support_allowed:
                        _reset_state(state, reason="no_feasible_initial_low")
                    else:
                        _start_cycle(
                            state=state,
                            plan=plan,
                            phase=initial_phase,
                            cycle_period_s=cycle_period_s,
                            genset_base_w=genset_base_w,
                            t_s=t_s,
                        )
                        cycle_started = True

            # Execute active cycle using energy progress rather than fixed duration.
            if bool(state.get("active", False)):
                strategic_selected = True
                phase = str(state.get("phase", "inactive")).lower().strip()
                p_c_pu = float(state.get("p_c_pu", 0.0))
                p_d_pu = float(state.get("p_d_pu", 0.0))
                p_l_pu = float(state.get("p_l_pu", p_l_mean_pu))
                foc_direct = float(state.get("foc_direct_kg_h", foc_direct))
                foc_avg = float(state.get("foc_avg_kg_h", foc_direct))
                saving_pct = float(state.get("saving_pct", 0.0))
                alpha_c = float(state.get("alpha_c", 0.0))

                if phase == "high":
                    phase_high = True
                    if not strategic_charge_allowed:
                        _switch_phase(state, "low", t_s)
                        phase_switched = True
                    else:
                        # Actual surplus relative to current load, not only mean PL.
                        desired_charge_pu = max(0.0, p_c_pu - requested_load_pu)
                        p_charge_max_pu_applied = min(desired_charge_pu, p_charge_cap_pu)
                        if p_charge_max_pu_applied > 1.0e-9:
                            battery.params["charge_enable"] = True
                            battery.params["charge_via"] = bess_conv.name
                            battery.params["soc_ref"] = min(soc_max_charge, strategic_soc_upper)
                            battery.params["p_charge_max_pu"] = p_charge_max_pu_applied
                            battery.params["k_charge"] = float(avg_cfg.get("k_charge", 10.0))
                            charge_commanded = True

                            state["progress_kwh"] = float(state.get("progress_kwh", 0.0)) + (
                                p_charge_max_pu_applied * genset_base_w / 1000.0
                            ) * (dt_s / 3600.0) * eta_c

                        if float(state.get("progress_kwh", 0.0)) >= float(state.get("e_charge_target_kwh", 1.0e9)):
                            _switch_phase(state, "low", t_s)
                            phase_switched = True

                elif phase == "low":
                    phase_low = True
                    if not strategic_support_allowed:
                        _reset_state(state, reason="support_not_allowed")
                    else:
                        desired_discharge_pu = max(0.0, requested_load_pu - p_d_pu)
                        p_discharge_req_pu = min(desired_discharge_pu, p_discharge_cap_pu)

                        out_bus = str(bess_conv.params.get("out_bus", bess_conv.bus))
                        if p_discharge_req_pu > 1.0e-9 and out_bus in ctx.buses:
                            lvdc_branch_base = ctx.buses[out_bus].base
                            desired_dab_out_w = max(
                                0.0,
                                supportable_branch_w - p_discharge_req_pu * genset_base_w,
                            )
                            strategic_dab_cap_override_pu = desired_dab_out_w / max(
                                lvdc_branch_base.s_base_va,
                                1.0e-9,
                            )

                            state["progress_kwh"] = float(state.get("progress_kwh", 0.0)) + (
                                p_discharge_req_pu * genset_base_w / 1000.0
                            ) * (dt_s / 3600.0) / max(eta_d, 1.0e-9)

                        if float(state.get("progress_kwh", 0.0)) >= float(state.get("e_discharge_target_kwh", 1.0e9)):
                            _reset_state(state, reason="cycle_completed")
                            cycle_completed = True

                progress_kwh = float(state.get("progress_kwh", 0.0))
                if str(state.get("phase", "inactive")).lower().strip() == "high":
                    target_kwh = float(state.get("e_charge_target_kwh", 0.0))
                elif str(state.get("phase", "inactive")).lower().strip() == "low":
                    target_kwh = float(state.get("e_discharge_target_kwh", 0.0))

    # DAB cap application.
    if dab is not None:
        physical_dab_p_max_pu = float(dab.params.get("p_max_pu", 1.0))
        metrics["dab_physical_p_max_pu"] = physical_dab_p_max_pu

        if charge_commanded and relax_cap_when_charging:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, charge_dab_p_max_pu)
            dab.params["p_max_pu"] = applied_dab_p_max_pu
            metrics["dab_charge_cap_applied"] = 1.0
            metrics["dab_peak_support_cap_applied"] = 0.0
            metrics["dab_avg_fuel_cap_applied"] = 0.0
            metrics["dab_preferred_cap_applied"] = 0.0

        elif strategic_dab_cap_override_pu is not None and strategic_support_allowed:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, max(0.0, strategic_dab_cap_override_pu))
            dab.params["p_max_pu"] = applied_dab_p_max_pu
            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 1.0
            metrics["dab_avg_fuel_cap_applied"] = 1.0
            metrics["dab_preferred_cap_applied"] = 0.0

        elif peak_support_allowed:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, preferred_dab_p_max_pu)
            dab.params["p_max_pu"] = applied_dab_p_max_pu
            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 1.0
            metrics["dab_avg_fuel_cap_applied"] = 0.0
            metrics["dab_preferred_cap_applied"] = 1.0

        else:
            applied_dab_p_max_pu = physical_dab_p_max_pu
            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 0.0
            metrics["dab_avg_fuel_cap_applied"] = 0.0
            metrics["dab_preferred_cap_applied"] = 0.0

        metrics["dab_applied_p_max_pu"] = applied_dab_p_max_pu
    else:
        metrics["dab_physical_p_max_pu"] = 0.0
        metrics["dab_applied_p_max_pu"] = 0.0
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 0.0
        metrics["dab_avg_fuel_cap_applied"] = 0.0
        metrics["dab_preferred_cap_applied"] = 0.0

    # Metrics: keep old names where possible so existing reports still work.
    metrics.update(
        {
            "avg_fuel_force_soc_recovery": 1.0 if force_soc_recovery else 0.0,
            "avg_fuel_recovery_reason_code": recovery_reason_code,
            "avg_fuel_strategic_selected": 1.0 if strategic_selected else 0.0,
            "avg_fuel_phase_high": 1.0 if phase_high else 0.0,
            "avg_fuel_phase_low": 1.0 if phase_low else 0.0,
            "avg_fuel_cycle_started": 1.0 if cycle_started else 0.0,
            "avg_fuel_phase_switched": 1.0 if phase_switched else 0.0,
            "avg_fuel_cycle_completed": 1.0 if cycle_completed else 0.0,
            "avg_fuel_p_low_pu": p_d_pu,
            "avg_fuel_p_high_pu": p_c_pu,
            "avg_fuel_p_l_pu": p_l_pu,
            "avg_fuel_direct_kg_h": foc_direct,
            "avg_fuel_candidate_kg_h": foc_avg,
            "avg_fuel_expected_saving_pct": saving_pct,
            "avg_fuel_alpha_high_fraction": alpha_c,
            "paper_cycle_progress_kwh": progress_kwh,
            "paper_cycle_target_kwh": target_kwh,
            "bess_charge_commanded": 1.0 if charge_commanded else 0.0,
            "bess_charge_p_max_pu_applied": p_charge_max_pu_applied,
        }
    )

    reverse_cfg = _get(supervisor, "reverse_dab", {}) or {}
    allow_reverse_dab = bool(reverse_cfg.get("allow_reverse_dab", False))
    mvdc_bess_support_enabled = bool(reverse_cfg.get("mvdc_bess_support_enabled", False))
    metrics["reverse_dab_allowed"] = 1.0 if allow_reverse_dab else 0.0
    metrics["mvdc_bess_support_enabled"] = 1.0 if mvdc_bess_support_enabled else 0.0
    metrics["reverse_dab_executed"] = 0.0

    return metrics
