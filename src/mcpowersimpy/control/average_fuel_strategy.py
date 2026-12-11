# Reference: M. R. Miyazaki, A. J. Sørensen and B. J. Vartdal,
# "Reduction of Fuel Consumption on Hybrid Marine Power Plants by Strategic
# Loading With Energy Storage Devices," IEEE Power and Energy Technology
# Systems Journal, 2016.
#
# This module implements the strategic-loading PMS/EEMS rule for
# mcpowersimpy. The implementation follows the paper's core idea:
#   - derive the generator Fuel Oil Consumption (FOC) curve from SFOC,
#   - select charging/discharging generator setpoints PC and PD such that
#       PC > PL > PD,
#   - minimize the weighted average fuel consumption from Eq. (5),
#   - execute an energy-balanced HIGH/LOW charge-discharge cycle,
#   - keep peak support and terminal SoC recovery as optional supervisory layers.
#
# Practical note for the current SST topology:
#   The BESS support is allocated through the SST branches. The controller first
#   reduces the forward DAB transfer to let the BESS support LVDC/LVAC loads.
#   If additional support is needed and enabled, it commands reverse DAB flow
#   so the BESS can also support the MVDC bus.
#
# v1 engine: the decision logic is unchanged from v0.1; its outputs are commands
# (control.interface: DAB output cap, DAB P-mode reference, charge command from
# control.charging) and bus demand is read through the bus roles "lvdc" and "lvac".

from __future__ import annotations

from typing import Any

from mcpowersimpy.control.charging import charge_via
from mcpowersimpy.control.interface import SupervisorView
from mcpowersimpy.core.contract import Unit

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


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _mode_flags(mode: str) -> dict[str, float]:
    m = mode.lower().strip()
    return {
        "mode_average_fuel_strategic_loading": 1.0
        if m
        in (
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
    basis: str = "legacy",
) -> float:
    """
    Estimate generator fuel-rate FOC [kg/h].

    ``legacy`` (default): FOC(P) = SFOC(P / S_rating) * P / 1000 with P the electrical output
    in kW (the v0.1 mapping: no generator loss, electrical basis). ``plant`` (WP8, opt-in): the
    genset's own mapping ``fuel_rate_at`` (losses, fuel power basis, engine rating), the same
    function the plant books its fuel with. The final fuel consumption is always computed by the
    plant model; this function is only used by the strategy.

    Memo (WP8): the value is a pure function of (basis, base, P) during a run and is kept on the
    genset object, so the candidate grid evaluates each operating point once (results unchanged).
    """
    if genset is None:
        return 0.0
    key = (basis, float(genset_base_w), float(p_load_pu_on_genset_base))
    memo = genset.__dict__.setdefault("_strategy_foc_memo", {})
    if key not in memo:
        memo[key] = _fuel_rate_eval(genset, genset_base_w, p_load_pu_on_genset_base, basis)
    return memo[key]


def _fuel_rate_eval(
    genset: Unit, genset_base_w: float, p_load_pu_on_genset_base: float, basis: str
) -> float:
    if basis == "plant":
        p_w = max(0.0, float(p_load_pu_on_genset_base)) * max(float(genset_base_w), 1.0e-9)
        return max(0.0, float(genset.fuel_rate_at(p_w)) * 3600.0)  # type: ignore[attr-defined]

    p_load_pu_on_genset_base = max(0.0, float(p_load_pu_on_genset_base))
    p_w = p_load_pu_on_genset_base * max(float(genset_base_w), 1.0e-9)
    p_kw = p_w / 1000.0

    s_rating_va = genset.params.get("s_rating_va")
    s_rating_va = float(genset_base_w if s_rating_va is None else s_rating_va)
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


def _sfoc_argument(genset: Unit, genset_base_w: float, p_pu: float, basis: str) -> float:
    """Argument of the SFOC curve (its axis: load pu or kW) at the electrical output p_pu."""
    p_w = max(0.0, float(p_pu)) * max(float(genset_base_w), 1.0e-9)
    curve = genset._sfoc  # type: ignore[attr-defined]
    if basis == "plant":
        from mcpowersimpy.core.contract import StepContext

        c = genset.cfg  # type: ignore[attr-defined]
        ctx = StepContext(0.0, 1.0, genset._buses)  # type: ignore[attr-defined]
        stator, fixed, gen = genset.losses_w(ctx, p_w, 0.0, on=True)  # type: ignore[attr-defined]
        x = (
            p_w + stator + fixed + gen
            if c.fuel_power_basis in ("p_internal", "mechanical")
            else p_w
        )
        base = (
            c.engine_rated_power_w
            if c.fuel_power_basis == "mechanical" and c.engine_rated_power_w is not None
            else genset.s_rating(ctx)  # type: ignore[attr-defined]
        )
    else:
        x = p_w
        s_rating = genset.params.get("s_rating_va")
        base = float(genset_base_w if s_rating is None else s_rating)
    return x / max(base, 1.0e-9) if curve.axis == "load_pu" else x / 1000.0


def _in_sfoc_range(genset: Unit, genset_base_w: float, p_pu: float, basis: str) -> bool:
    """The operating point lies within the SFOC data points (no extrapolation; WP8 option)."""
    curve = getattr(genset, "_sfoc", None)
    if curve is None or len(curve.xs) < 2:
        return True
    x = _sfoc_argument(genset, genset_base_w, p_pu, basis)
    return curve.xs[0] - 1e-12 <= x <= curve.xs[-1] + 1e-12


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
    basis: str = "legacy",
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

    foc_direct = _fuel_rate_kg_h(genset, genset_base_w, p_l_pu, basis)
    foc_c = _fuel_rate_kg_h(genset, genset_base_w, p_c_pu, basis)
    foc_d = _fuel_rate_kg_h(genset, genset_base_w, p_d_pu, basis)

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
    basis: str = "legacy",
    bound_to_sfoc_range: bool = False,
) -> dict[str, float] | None:
    """
    Linear-grid version of the paper's numerical solution. With ``bound_to_sfoc_range`` (WP8,
    opt-in) candidates whose charge or discharge point lies outside the SFOC data points are
    skipped (no decision on an extrapolated curve).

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
        if bound_to_sfoc_range and not _in_sfoc_range(genset, genset_base_w, p_c, basis):
            continue
        for p_d in _linspace(pd_lo, pd_hi, candidate_count):
            if bound_to_sfoc_range and not _in_sfoc_range(genset, genset_base_w, p_d, basis):
                continue
            result = _evaluate_paper_candidate(
                genset=genset,
                genset_base_w=genset_base_w,
                p_l_pu=p_l_pu,
                p_c_pu=p_c,
                p_d_pu=p_d,
                eta_c=eta_c,
                eta_d=eta_d,
                basis=basis,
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
# DAB/BESS support allocation helpers
# -----------------------------------------------------------------------------


def _lvdc_branch_demand_w(
    *,
    view: SupervisorView,
    inv_eta_assumed: float,
) -> float:
    """Approximate LVDC-side demand required by local LVDC and LVAC loads (bus roles)."""
    lvdc_load_w = max(0.0, view.demand_w(view.bus("lvdc")))
    lvac_load_w = max(0.0, view.demand_w(view.bus("lvac")))
    inv_eta_assumed = _clamp(float(inv_eta_assumed), 1.0e-6, 1.0)
    return lvdc_load_w + lvac_load_w / inv_eta_assumed


def _battery_lvdc_output_cap_w(
    *,
    view: SupervisorView,
    bess_conv: Unit | None,
    battery: Unit | None,
    base_lvdc_s_va: float,
) -> float:
    """
    Estimate maximum LVDC output available from BESS through its converter.

    This is a supervisory estimate only. Component models and the network balance still
    enforce the detailed flows and losses.
    """
    if bess_conv is None or battery is None:
        return 0.0

    bess_conv_pmax_pu = max(0.0, view.p_max_pu(bess_conv))
    bess_conv_lvdc_cap_w = bess_conv_pmax_pu * max(base_lvdc_s_va, 1.0e-9)

    batt_discharge_ess_w = view.battery_discharge_w(battery)

    eta_bess_conv = view.eta_at(bess_conv, 0.1)
    batt_to_lvdc_cap_w = eta_bess_conv * batt_discharge_ess_w

    return min(bess_conv_lvdc_cap_w, batt_to_lvdc_cap_w)


def _dab_reverse_mvdc_support_potential_w(
    *,
    view: SupervisorView,
    dab: Unit | None,
    base_lvdc_s_va: float,
    peak_cfg: dict[str, Any],
    soc: float,
    branch_w: float,
    bess_lvdc_output_cap_w: float,
) -> float:
    """Estimate possible MVDC support through reverse DAB, after LVDC branch demand."""
    if dab is None:
        return 0.0
    if not bool(peak_cfg.get("allow_reverse_to_mvdc", False)):
        return 0.0

    reverse_soc_min = float(peak_cfg.get("reverse_soc_min", 0.45))
    if soc <= reverse_soc_min:
        return 0.0

    reverse_lvdc_headroom_w = max(0.0, bess_lvdc_output_cap_w - branch_w)
    if reverse_lvdc_headroom_w <= 1.0e-9:
        return 0.0

    dab_reverse_cap_pu = view.reverse_cap_pu(dab)

    reverse_max_pu = max(0.0, float(peak_cfg.get("reverse_max_pu", dab_reverse_cap_pu)))
    reverse_draw_cap_w = min(reverse_max_pu, dab_reverse_cap_pu) * max(base_lvdc_s_va, 1.0e-9)
    eta_dab = view.eta_at(dab, min(reverse_max_pu, dab_reverse_cap_pu))

    return eta_dab * min(reverse_lvdc_headroom_w, reverse_draw_cap_w)


def _init_support_metrics(metrics: dict[str, float]) -> None:
    """Initialize support-allocation metrics so CSV columns remain stable."""
    defaults = {
        "peak_shaving_enabled": 0.0,
        "peak_shaving_action_none": 1.0,
        "peak_shaving_action_forward_cap": 0.0,
        "peak_shaving_action_reverse": 0.0,
        "peak_shaving_required_support_w": 0.0,
        "peak_shaving_achieved_support_w": 0.0,
        "peak_shaving_forward_dab_supply_w": 0.0,
        "peak_shaving_reverse_lvdc_draw_w": 0.0,
        "peak_shaving_reverse_mvdc_support_w": 0.0,
        "strategic_support_action_forward_cap": 0.0,
        "strategic_support_action_reverse": 0.0,
        "strategic_support_required_w": 0.0,
        "strategic_support_achieved_w": 0.0,
        "strategic_support_forward_dab_supply_w": 0.0,
        "strategic_support_reverse_lvdc_draw_w": 0.0,
        "strategic_support_reverse_mvdc_support_w": 0.0,
        "reverse_dab_executed": 0.0,
        "reverse_dab_p_ref_pu": 0.0,
        "reverse_dab_p_lvdc_draw_w": 0.0,
        "reverse_dab_p_mvdc_support_w": 0.0,
    }
    for key, value in defaults.items():
        metrics.setdefault(key, value)


def _apply_dab_support_allocator(
    *,
    view: SupervisorView,
    metrics: dict[str, float],
    dab: Unit | None,
    bess_conv: Unit | None,
    battery: Unit | None,
    peak_cfg: dict[str, Any],
    required_support_w: float,
    soc: float,
    source: str,
) -> dict[str, float | str]:
    """
    Allocate BESS support through the SST branches.

    The allocator is used by both:
      - strategic-loading LOW phase, where required_support_w = PL - PD, and
      - fallback peak shaving, where required_support_w is the support needed
        to keep the genset near a cap.

    Allocation order, consistent with the SST architecture:
      1. Reduce forward MVDC->LVDC DAB transfer, so BESS supports LVDC/LVAC.
      2. If required support exceeds the LVDC/LVAC branch demand, command
         reverse LVDC->MVDC DAB support, if enabled and feasible.
    """
    _init_support_metrics(metrics)

    required_support_w = max(0.0, float(required_support_w))
    if required_support_w <= 1.0e-9 or dab is None or bess_conv is None or battery is None:
        return {"action": "none", "achieved_support_w": 0.0}

    lvdc_s_base_va = view.s_base(view.output_bus(dab))  # DAB output: LV side
    inv_eta = float(
        peak_cfg.get("lvac_eta_assumed", peak_cfg.get("lvac_inverter_eta_assumed", 0.96))
    )
    branch_w = _lvdc_branch_demand_w(
        view=view,
        inv_eta_assumed=inv_eta,
    )
    bess_lvdc_cap_w = _battery_lvdc_output_cap_w(
        view=view,
        bess_conv=bess_conv,
        battery=battery,
        base_lvdc_s_va=lvdc_s_base_va,
    )

    support_lvdc_first = bool(peak_cfg.get("support_lvdc_first", True))
    allow_reverse = bool(peak_cfg.get("allow_reverse_to_mvdc", False))

    prefix = "strategic_support" if source == "strategic_low" else "peak_shaving"
    metrics[f"{prefix}_required_w"] = required_support_w
    metrics[f"{prefix}_lvdc_branch_demand_w"] = branch_w
    metrics[f"{prefix}_bess_lvdc_output_cap_w"] = bess_lvdc_cap_w

    if source != "strategic_low":
        metrics["peak_shaving_enabled"] = 1.0
        metrics["peak_shaving_required_support_w"] = required_support_w

    # Region 1: support can be achieved by reducing forward DAB supply.
    if support_lvdc_first and required_support_w <= branch_w:
        desired_forward_dab_supply_w = max(0.0, branch_w - required_support_w)
        physical_pmax_pu = max(0.0, view.p_max_pu(dab))
        physical_forward_cap_w = physical_pmax_pu * max(lvdc_s_base_va, 1.0e-9)

        applied_forward_supply_w = min(desired_forward_dab_supply_w, physical_forward_cap_w)
        achieved_support_w = max(0.0, branch_w - applied_forward_supply_w)

        if achieved_support_w > bess_lvdc_cap_w:
            achieved_support_w = bess_lvdc_cap_w
            applied_forward_supply_w = max(0.0, branch_w - achieved_support_w)

        applied_p_max_pu = applied_forward_supply_w / max(lvdc_s_base_va, 1.0e-9)
        view.limit_output(dab, applied_p_max_pu)

        if source == "strategic_low":
            metrics["strategic_support_action_forward_cap"] = 1.0
            metrics["strategic_support_forward_dab_supply_w"] = applied_forward_supply_w
            metrics["strategic_support_achieved_w"] = achieved_support_w
        else:
            metrics["peak_shaving_action_none"] = 0.0
            metrics["peak_shaving_action_forward_cap"] = 1.0
            metrics["peak_shaving_forward_dab_supply_w"] = applied_forward_supply_w
            metrics["peak_shaving_achieved_support_w"] = achieved_support_w

        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_avg_fuel_cap_applied"] = 1.0 if source == "strategic_low" else 0.0
        metrics["dab_reverse_support_cap_applied"] = 0.0
        metrics["dab_applied_by_support_allocator"] = 1.0
        metrics["dab_allocator_applied_p_max_pu"] = applied_p_max_pu

        return {"action": "forward_cap", "achieved_support_w": achieved_support_w}

    # Region 2: BESS first supplies the whole LVDC/LVAC branch.
    branch_support_w = min(branch_w, bess_lvdc_cap_w)

    if not allow_reverse:
        view.limit_output(dab, 0.0)
        if source == "strategic_low":
            metrics["strategic_support_action_forward_cap"] = 1.0
            metrics["strategic_support_forward_dab_supply_w"] = 0.0
            metrics["strategic_support_achieved_w"] = branch_support_w
        else:
            metrics["peak_shaving_action_none"] = 0.0
            metrics["peak_shaving_action_forward_cap"] = 1.0
            metrics["peak_shaving_forward_dab_supply_w"] = 0.0
            metrics["peak_shaving_achieved_support_w"] = branch_support_w

        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_avg_fuel_cap_applied"] = 1.0 if source == "strategic_low" else 0.0
        metrics["dab_reverse_support_cap_applied"] = 0.0
        metrics["dab_applied_by_support_allocator"] = 1.0
        metrics["dab_allocator_applied_p_max_pu"] = 0.0
        return {"action": "forward_cap", "achieved_support_w": branch_support_w}

    reverse_soc_min = float(peak_cfg.get("reverse_soc_min", 0.45))
    if soc <= reverse_soc_min:
        view.limit_output(dab, 0.0)
        metrics["reverse_dab_blocked_by_soc"] = 1.0
        if source == "strategic_low":
            metrics["strategic_support_action_forward_cap"] = 1.0
            metrics["strategic_support_achieved_w"] = branch_support_w
        else:
            metrics["peak_shaving_action_none"] = 0.0
            metrics["peak_shaving_action_forward_cap"] = 1.0
            metrics["peak_shaving_achieved_support_w"] = branch_support_w
        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_avg_fuel_cap_applied"] = 1.0 if source == "strategic_low" else 0.0
        metrics["dab_reverse_support_cap_applied"] = 0.0
        metrics["dab_applied_by_support_allocator"] = 1.0
        metrics["dab_allocator_applied_p_max_pu"] = 0.0
        return {"action": "forward_cap", "achieved_support_w": branch_support_w}

    metrics["reverse_dab_blocked_by_soc"] = 0.0

    extra_mvdc_support_w = max(0.0, required_support_w - branch_w)
    reverse_lvdc_headroom_w = max(0.0, bess_lvdc_cap_w - branch_w)

    dab_reverse_cap_pu = view.reverse_cap_pu(dab)

    reverse_max_pu = max(0.0, float(peak_cfg.get("reverse_max_pu", dab_reverse_cap_pu)))
    reverse_max_pu = min(reverse_max_pu, dab_reverse_cap_pu)
    reverse_draw_cap_w = reverse_max_pu * max(lvdc_s_base_va, 1.0e-9)
    eta_dab = view.eta_at(dab, reverse_max_pu)
    requested_lvdc_draw_w = extra_mvdc_support_w / max(eta_dab, 1.0e-6)
    applied_lvdc_draw_w = min(requested_lvdc_draw_w, reverse_draw_cap_w, reverse_lvdc_headroom_w)

    if applied_lvdc_draw_w <= 1.0e-6:
        view.limit_output(dab, 0.0)
        if source == "strategic_low":
            metrics["strategic_support_action_forward_cap"] = 1.0
            metrics["strategic_support_achieved_w"] = branch_support_w
        else:
            metrics["peak_shaving_action_none"] = 0.0
            metrics["peak_shaving_action_forward_cap"] = 1.0
            metrics["peak_shaving_achieved_support_w"] = branch_support_w
        metrics["reverse_dab_blocked_by_capacity"] = 1.0
        metrics["reverse_dab_lvdc_headroom_w"] = reverse_lvdc_headroom_w
        metrics["dab_peak_support_cap_applied"] = 1.0
        metrics["dab_avg_fuel_cap_applied"] = 1.0 if source == "strategic_low" else 0.0
        metrics["dab_reverse_support_cap_applied"] = 0.0
        metrics["dab_applied_by_support_allocator"] = 1.0
        metrics["dab_allocator_applied_p_max_pu"] = 0.0
        return {"action": "forward_cap", "achieved_support_w": branch_support_w}

    metrics["reverse_dab_blocked_by_capacity"] = 0.0

    p_ref_pu = -applied_lvdc_draw_w / max(lvdc_s_base_va, 1.0e-9)
    view.follow_output(dab, p_ref_pu)

    reverse_mvdc_support_w = eta_dab * applied_lvdc_draw_w
    achieved_support_w = branch_support_w + reverse_mvdc_support_w

    if source == "strategic_low":
        metrics["strategic_support_action_reverse"] = 1.0
        metrics["strategic_support_reverse_lvdc_draw_w"] = applied_lvdc_draw_w
        metrics["strategic_support_reverse_mvdc_support_w"] = reverse_mvdc_support_w
        metrics["strategic_support_achieved_w"] = achieved_support_w
    else:
        metrics["peak_shaving_action_none"] = 0.0
        metrics["peak_shaving_action_reverse"] = 1.0
        metrics["peak_shaving_reverse_lvdc_draw_w"] = applied_lvdc_draw_w
        metrics["peak_shaving_reverse_mvdc_support_w"] = reverse_mvdc_support_w
        metrics["peak_shaving_achieved_support_w"] = achieved_support_w

    metrics["reverse_dab_executed"] = 1.0
    metrics["reverse_dab_p_ref_pu"] = p_ref_pu
    metrics["reverse_dab_p_lvdc_draw_w"] = applied_lvdc_draw_w
    metrics["reverse_dab_p_mvdc_support_w"] = reverse_mvdc_support_w
    metrics["reverse_dab_eta_assumed"] = eta_dab
    metrics["reverse_dab_lvdc_headroom_w"] = reverse_lvdc_headroom_w
    metrics["dab_peak_support_cap_applied"] = 1.0
    metrics["dab_avg_fuel_cap_applied"] = 1.0 if source == "strategic_low" else 0.0
    metrics["dab_reverse_support_cap_applied"] = 1.0
    metrics["dab_applied_by_support_allocator"] = 1.0
    metrics["dab_allocator_applied_p_max_pu"] = view.p_max_pu(dab)

    return {"action": "reverse", "achieved_support_w": achieved_support_w}


# -----------------------------------------------------------------------------
# Main PMS hook
# -----------------------------------------------------------------------------


def apply_average_fuel_strategic_loading_pms(
    view: SupervisorView, supervisor: Any
) -> dict[str, float]:
    """
    Paper-based average-fuel strategic-loading PMS.

    Actions are commands on ``view`` (held until the next supervisor run); unit parameters
    are not changed. The strategy state is kept in the ``supervisor`` settings dict.
    """
    base_demand_w_by_bus = view.demand_w_by_bus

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

    genset = view.unit("genset")
    dab = view.unit("dab")
    bess_conv = view.unit("bess_converter")
    battery = view.unit("battery")

    total_requested_load_w = sum(max(0.0, float(v)) for v in base_demand_w_by_bus.values())
    metrics["requested_load_w"] = total_requested_load_w

    if genset is not None:
        genset_base_w = view.s_base(genset.port_buses[genset.regulated_port()])
    else:
        genset_base_w = 1.0

    requested_load_pu = total_requested_load_w / max(genset_base_w, 1.0e-9)
    metrics["requested_load_pu_on_genset_base"] = requested_load_pu

    bess_cfg = _get(supervisor, "bess", {}) or {}
    avg_cfg = _get(supervisor, "average_fuel_strategy", {}) or {}
    dab_cfg = _get(supervisor, "dab", {}) or {}
    peak_cfg = _get(supervisor, "peak_shaving", {}) or {}

    strategy_enabled = bool(avg_cfg.get("enabled", True))
    metrics["average_fuel_strategy_enabled"] = 1.0 if strategy_enabled else 0.0

    state = _get_strategy_state(supervisor)
    dt_s = float(view.dt_s or 0.0)
    t_s = float(view.t_s or 0.0)

    # BESS state and limits.
    soc = view.soc(battery)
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
        eta_c = eta_roundtrip**0.5
        eta_d = eta_roundtrip**0.5

    cycle_period_s = max(1.0, float(avg_cfg.get("cycle_period_s", 300.0)))
    candidate_count = max(3, int(avg_cfg.get("candidate_count", 31)))
    min_expected_saving_pct = float(avg_cfg.get("min_expected_saving_pct", 0.1))
    fuel_basis = str(avg_cfg.get("fuel_basis", "legacy"))
    if fuel_basis not in ("legacy", "plant"):
        raise ValueError(
            f"average_fuel_strategy.fuel_basis must be legacy or plant ({fuel_basis!r})"
        )
    bound_to_sfoc_range = bool(avg_cfg.get("bound_candidates_to_sfoc_range", False))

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

    disable_strategy_in_terminal_window = bool(
        avg_cfg.get("disable_strategy_in_terminal_window", True)
    )
    strategy_start_allowed = not (disable_strategy_in_terminal_window and in_terminal_window)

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
            "avg_fuel_terminal_soc_correction_enabled": 1.0
            if terminal_soc_correction_enabled
            else 0.0,
            "avg_fuel_in_terminal_window": 1.0 if in_terminal_window else 0.0,
            "avg_fuel_peak_support_soc_min": peak_support_soc_min,
            "avg_fuel_fallback_peak_support_enabled": 1.0 if fallback_peak_support_enabled else 0.0,
            "dab_relax_cap_when_charging": 1.0 if relax_cap_when_charging else 0.0,
            "dab_charge_p_max_pu": charge_dab_p_max_pu,
        }
    )

    # Branch-aware BESS capabilities.
    inv_eta_assumed = _clamp(
        float(peak_cfg.get("lvac_eta_assumed", avg_cfg.get("lvac_inverter_eta_assumed", 0.96))),
        1.0e-3,
        1.0,
    )

    supportable_branch_w = _lvdc_branch_demand_w(
        view=view,
        inv_eta_assumed=inv_eta_assumed,
    )
    supportable_branch_pu = supportable_branch_w / max(genset_base_w, 1.0e-9)

    if bess_conv is not None:
        base_lvdc_s_va = view.s_base(view.output_bus(bess_conv))
    else:
        base_lvdc_s_va = genset_base_w

    bess_lvdc_output_cap_w = _battery_lvdc_output_cap_w(
        view=view,
        bess_conv=bess_conv,
        battery=battery,
        base_lvdc_s_va=base_lvdc_s_va,
    )

    reverse_mvdc_support_potential_w = _dab_reverse_mvdc_support_potential_w(
        view=view,
        dab=dab,
        base_lvdc_s_va=base_lvdc_s_va,
        peak_cfg=peak_cfg,
        soc=soc,
        branch_w=supportable_branch_w,
        bess_lvdc_output_cap_w=bess_lvdc_output_cap_w,
    )

    strategic_support_capacity_w = (
        min(supportable_branch_w, bess_lvdc_output_cap_w) + reverse_mvdc_support_potential_w
    )
    strategic_support_capacity_pu = strategic_support_capacity_w / max(genset_base_w, 1.0e-9)

    if battery is not None:
        batt_discharge_cap_pu = view.battery_discharge_w(battery) / max(genset_base_w, 1.0e-9)
        batt_charge_cap_pu = view.battery_charge_w(battery) / max(genset_base_w, 1.0e-9)
    else:
        batt_discharge_cap_pu = p_discharge_max_pu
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
        min(p_charge_max_pu, max(0.0, batt_charge_cap_pu)) if strategic_charge_allowed else 0.0
    )
    p_discharge_cap_pu = (
        min(
            p_discharge_max_pu,
            max(0.0, batt_discharge_cap_pu),
            max(0.0, strategic_support_capacity_pu),
        )
        if strategic_support_allowed
        else 0.0
    )
    p_recovery_charge_cap_pu = (
        min(p_charge_max_pu, max(0.0, batt_charge_cap_pu)) if charge_allowed else 0.0
    )

    metrics.update(
        {
            "avg_fuel_supportable_branch_w": supportable_branch_w,
            "avg_fuel_supportable_branch_pu": supportable_branch_pu,
            "avg_fuel_bess_lvdc_output_cap_w": bess_lvdc_output_cap_w,
            "avg_fuel_reverse_mvdc_support_potential_w": reverse_mvdc_support_potential_w,
            "avg_fuel_strategic_support_capacity_w": strategic_support_capacity_w,
            "avg_fuel_strategic_support_capacity_pu": strategic_support_capacity_pu,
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
    support_allocator_action = "none"
    _init_support_metrics(metrics)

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
    foc_direct = (
        _fuel_rate_kg_h(genset, genset_base_w, p_l_mean_pu, fuel_basis)
        if genset is not None
        else 0.0
    )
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
                charge_via(
                    view,
                    battery,
                    bess_conv,
                    soc_ref=terminal_soc_target if in_terminal_window else soc_target,
                    p_charge_max_pu=p_charge_max_pu_applied,
                    k_charge=float(avg_cfg.get("k_charge", 10.0)),
                )
                charge_commanded = True
        else:
            # Start a new plan if there is no active cycle.
            if strategy_start_allowed and not bool(state.get("active", False)):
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
                    basis=fuel_basis,
                    bound_to_sfoc_range=bound_to_sfoc_range,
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
            elif not strategy_start_allowed and bool(state.get("active", False)):
                _reset_state(state, reason="terminal_window_strategy_disabled")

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
                        desired_charge_pu_raw = p_c_pu - requested_load_pu

                        if desired_charge_pu_raw <= 0.5 * min_charge_delta_pu:
                            _reset_state(state, reason="high_phase_no_charge_margin")
                        else:
                            desired_charge_pu = max(0.0, desired_charge_pu_raw)
                            p_charge_max_pu_applied = min(desired_charge_pu, p_charge_cap_pu)

                            if p_charge_max_pu_applied > 1.0e-9:
                                charge_via(
                                    view,
                                    battery,
                                    bess_conv,
                                    soc_ref=min(soc_max_charge, strategic_soc_upper),
                                    p_charge_max_pu=p_charge_max_pu_applied,
                                    k_charge=float(avg_cfg.get("k_charge", 10.0)),
                                )
                                charge_commanded = True

                                state["progress_kwh"] = (
                                    float(state.get("progress_kwh", 0.0))
                                    + (p_charge_max_pu_applied * genset_base_w / 1000.0)
                                    * (dt_s / 3600.0)
                                    * eta_c
                                )

                        if float(state.get("progress_kwh", 0.0)) >= float(
                            state.get("e_charge_target_kwh", 1.0e9)
                        ):
                            _switch_phase(state, "low", t_s)
                            phase_switched = True

                elif phase == "low":
                    phase_low = True
                    if not strategic_support_allowed:
                        _reset_state(state, reason="support_not_allowed")
                    else:
                        desired_discharge_pu_raw = requested_load_pu - p_d_pu

                        if desired_discharge_pu_raw <= 0.5 * min_discharge_delta_pu:
                            _reset_state(state, reason="low_phase_no_discharge_margin")
                        else:
                            desired_discharge_pu = max(0.0, desired_discharge_pu_raw)
                            p_discharge_req_pu = min(desired_discharge_pu, p_discharge_cap_pu)

                            achieved_discharge_pu = 0.0

                            if p_discharge_req_pu > 1.0e-9:
                                support_result = _apply_dab_support_allocator(
                                    view=view,
                                    metrics=metrics,
                                    dab=dab,
                                    bess_conv=bess_conv,
                                    battery=battery,
                                    peak_cfg=peak_cfg,
                                    required_support_w=p_discharge_req_pu * genset_base_w,
                                    soc=soc,
                                    source="strategic_low",
                                )
                                support_allocator_action = str(support_result.get("action", "none"))
                                achieved_support_w = float(
                                    support_result.get("achieved_support_w", 0.0)
                                )
                                achieved_discharge_pu = achieved_support_w / max(
                                    genset_base_w, 1.0e-9
                                )

                            if achieved_discharge_pu > 1.0e-9:
                                state["progress_kwh"] = float(state.get("progress_kwh", 0.0)) + (
                                    achieved_discharge_pu * genset_base_w / 1000.0
                                ) * (dt_s / 3600.0) / max(eta_d, 1.0e-9)

                        if float(state.get("progress_kwh", 0.0)) >= float(
                            state.get("e_discharge_target_kwh", 1.0e9)
                        ):
                            _reset_state(state, reason="cycle_completed")
                            cycle_completed = True

                progress_kwh = float(state.get("progress_kwh", 0.0))
                if str(state.get("phase", "inactive")).lower().strip() == "high":
                    target_kwh = float(state.get("e_charge_target_kwh", 0.0))
                elif str(state.get("phase", "inactive")).lower().strip() == "low":
                    target_kwh = float(state.get("e_discharge_target_kwh", 0.0))

    # Fallback peak shaving, used only when no strategic/recovery command has
    # already applied a DAB support allocation. This is a supervisory safety
    # layer consistent with the reference paper's description of bounded/smoothed
    # generator-set loading; it does not replace the paper PC/PD strategic cycle.
    if (
        support_allocator_action == "none"
        and not charge_commanded
        and peak_support_allowed
        and bool(peak_cfg.get("enabled", False))
    ):
        start_pu = float(peak_cfg.get("genset_start_pu", 0.85))
        target_pu = min(float(peak_cfg.get("genset_target_pu", start_pu)), start_pu)
        metrics["peak_shaving_start_pu"] = start_pu
        metrics["peak_shaving_target_pu"] = target_pu
        metrics["peak_shaving_requested_load_pu"] = requested_load_pu

        if requested_load_pu > start_pu:
            required_support_w = max(0.0, total_requested_load_w - target_pu * genset_base_w)
            support_result = _apply_dab_support_allocator(
                view=view,
                metrics=metrics,
                dab=dab,
                bess_conv=bess_conv,
                battery=battery,
                peak_cfg=peak_cfg,
                required_support_w=required_support_w,
                soc=soc,
                source="fallback_peak_shaving",
            )
            support_allocator_action = str(support_result.get("action", "none"))

    # DAB cap application.
    if dab is not None:
        physical_dab_p_max_pu = view.p_max_pu(dab)
        metrics["dab_physical_p_max_pu"] = physical_dab_p_max_pu

        if charge_commanded and relax_cap_when_charging:
            applied_dab_p_max_pu = min(physical_dab_p_max_pu, charge_dab_p_max_pu)
            view.limit_output(dab, applied_dab_p_max_pu)
            metrics["dab_charge_cap_applied"] = 1.0
            metrics["dab_peak_support_cap_applied"] = 0.0
            metrics["dab_avg_fuel_cap_applied"] = 0.0
            metrics["dab_reverse_support_cap_applied"] = 0.0

        elif support_allocator_action in ("forward_cap", "reverse"):
            # The support allocator already set either a forward DAB cap or a
            # reverse manual setpoint. Do not override it here.
            applied_dab_p_max_pu = float(
                metrics.get("dab_allocator_applied_p_max_pu", physical_dab_p_max_pu)
            )
            metrics.setdefault("dab_charge_cap_applied", 0.0)
            metrics.setdefault("dab_peak_support_cap_applied", 1.0)
            metrics.setdefault("dab_avg_fuel_cap_applied", 0.0)
            metrics.setdefault(
                "dab_reverse_support_cap_applied",
                1.0 if support_allocator_action == "reverse" else 0.0,
            )

        else:
            applied_dab_p_max_pu = physical_dab_p_max_pu
            metrics["dab_charge_cap_applied"] = 0.0
            metrics["dab_peak_support_cap_applied"] = 0.0
            metrics["dab_avg_fuel_cap_applied"] = 0.0
            metrics["dab_reverse_support_cap_applied"] = 0.0

        metrics["dab_applied_p_max_pu"] = applied_dab_p_max_pu
    else:
        metrics["dab_physical_p_max_pu"] = 0.0
        metrics["dab_applied_p_max_pu"] = 0.0
        metrics["dab_charge_cap_applied"] = 0.0
        metrics["dab_peak_support_cap_applied"] = 0.0
        metrics["dab_avg_fuel_cap_applied"] = 0.0
        metrics["dab_reverse_support_cap_applied"] = 0.0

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

    return metrics
