from __future__ import annotations

from dataclasses import dataclass
import csv
import math
from typing import Dict, Any, List, Tuple

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.resources import resolve_data_path, register_provenance


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass
class Pwl1D:
    """Piecewise-linear y(x) with clamping."""
    xs: List[float]
    ys: List[float]

    def __call__(self, x: float) -> float:
        x = float(x)
        if x <= self.xs[0]:
            return float(self.ys[0])
        if x >= self.xs[-1]:
            return float(self.ys[-1])
        for i in range(len(self.xs) - 1):
            x0, x1 = self.xs[i], self.xs[i + 1]
            if x0 <= x <= x1:
                y0, y1 = self.ys[i], self.ys[i + 1]
                a = (x - x0) / (x1 - x0)
                return float(y0 + a * (y1 - y0))
        return float(self.ys[-1])


class BatteryPack(Unit):
    """
    BatteryPack using simple equivalent-circuit model:

    Terminal voltage:
      v_b = ocv(soc) - r0*i_b - v_p

    Polarization (1-RC Thevenin):
      dv_p/dt = -(1/tau_p)*v_p + (r_p/tau_p)*i_b

    Battery terminal power:
      p_b = v_b * i_b

    SoC update (coulomb counting with coulombic efficiency on charge):
      soc_dot = - i_b / Q_max                  (discharge i_b >= 0)
      soc_dot = - eta_c * i_b / Q_max          (charge i_b < 0)

    Internal losses
        p_loss_int = p_r0 + p_rp

    Notes:
      - Sign convention: i_b > 0 discharge, i_b < 0 charge.
      - Bus injection: +P means the battery supplies the LVDC bus.
    """

    def initialize(self, ctx: SimulationContext) -> None:
        # --- state ---
        self.soc = float(self.params.get("soc_init", 0.5))
        self.soh = float(self.params.get("soh_init", 1.0))
        self.vp = float(self.params.get("vp_init_v", 0.0))
        self.i_prev = float(self.params.get("i_init_a", 0.0))

        # --- capacity ---
        self.q_nom_ah = float(self.params.get("q_nom_ah", 1000.0))
        self.q_nom_c = self.q_nom_ah * 3600.0
        self.eta_c = float(self.params.get("eta_c", 0.98))

        # --- limits ---
        self.soc_min = float(self.params.get("soc_min", 0.05))
        self.soc_max = float(self.params.get("soc_max", 0.95))
        self.i_discharge_max = float(self.params.get("i_discharge_max_a", 2000.0))
        self.i_charge_max = float(self.params.get("i_charge_max_a", 2000.0))  # magnitude
        self.di_max = float(self.params.get("di_max_a_per_s", 1e9))

        # --- C-rate limits ---
        # If not provided, system falls back to current limits only.
        self.c_discharge_max = float(self.params.get("c_discharge_max", 10.0))  # e.g., 1C, 2C...
        self.c_charge_max = float(self.params.get("c_charge_max", 10.0))

        # --- ECM parameters (1-RC Thevenin) ---
        self.r0 = float(self.params.get("r0_ohm", 0.02))
        self.rp = float(self.params.get("rp_ohm", 0.02))
        self.tau_p = float(self.params.get("tau_p_s", 20.0))

        # --- power limits in pu (bus base) ---
        self.p_max_pu = float(self.params.get("p_max_pu", 0.3))
        self.p_min_pu = float(self.params.get("p_min_pu", -0.3))

        # --- OCV curve ---
        self.ocv_curve = None
        ocv_cfg = self.params.get("ocv", None)
        if isinstance(ocv_cfg, dict) and str(ocv_cfg.get("type", "")).lower() == "csv":
            p = resolve_data_path(str(ocv_cfg["file"]), ctx.base_dir)
            register_provenance(ctx.provenance, p, kind="battery_ocv_curve")
            xs, ys = [], []
            with p.open("r", encoding="utf-8") as f:
                r = csv.DictReader(f)
                for row in r:
                    xs.append(float(row["soc"]))
                    ys.append(float(row["ocv_v"]))
            self.ocv_curve = Pwl1D(xs=xs, ys=ys)
        else:
            # fallback linear OCV
            self.v_min = float(self.params.get("v_min_v", 700.0))
            self.v_max = float(self.params.get("v_max_v", 900.0))

    def _ocv(self, soc: float) -> float:
        soc = _clamp(soc, 0.0, 1.0)
        if self.ocv_curve is not None:
            return float(self.ocv_curve(soc))
        return float(self.v_min + (self.v_max - self.v_min) * soc)
    
    def available_p_range_pu(self, ctx: SimulationContext) -> Tuple[float, float]:
        base = ctx.buses[self.bus].base
        pmin, pmax = self.p_min_pu, self.p_max_pu

        # SoC gating
        if self.soc <= self.soc_min + 1e-6:
            pmax = 0.0
        if self.soc >= self.soc_max - 1e-6:
            pmin = 0.0

        # C-rate based tightening (approximate max power from I-limits)
        i_dis_max_eff, i_chg_max_eff, _ = self._effective_current_limits()
        v_ocv = self._ocv(_clamp(self.soc, 0.0, 1.0))
        v_th = v_ocv - self.vp
        r0 = max(self.r0, 1e-9)

        # approximate discharge power at Imax: P = (v_th - r0*I)*I
        p_dis_w = max(0.0, (v_th - r0 * i_dis_max_eff) * i_dis_max_eff)

        # approximate charge power at -Imax
        i_ch = -i_chg_max_eff
        p_ch_w = min(0.0, (v_th - r0 * i_ch) * i_ch)  # negative

        pmax = min(pmax, p_dis_w / base.s_base_va)
        pmin = max(pmin, p_ch_w / base.s_base_va)
        return (pmin, pmax)
    
    def available_discharge_bus_w(self, ctx: SimulationContext) -> float:
        """
        Maximum discharge power currently available on the battery bus, in W.
        """
        base = ctx.buses[self.bus].base
        _, pmax_pu = self.available_p_range_pu(ctx)
        return max(0.0, pmax_pu) * base.s_base_va

    def available_charge_bus_w(self, ctx: SimulationContext) -> float:
        """
        Maximum charge-accepting power currently available on the battery bus, in W.
        Positive magnitude.
        """
        base = ctx.buses[self.bus].base
        pmin_pu, _ = self.available_p_range_pu(ctx)
        return max(0.0, -pmin_pu) * base.s_base_va

    def _effective_current_limits(self) -> tuple[float, float, float]:
        """
        Returns (i_dis_max_a, i_chg_max_a, q_max_ah).
        Charge limit is returned as a positive magnitude.
        """
        q_max_ah = max(self.soh, 1e-6) * self.q_nom_ah

        # C-rate-derived current limits
        i_dis_c = self.c_discharge_max * q_max_ah
        i_chg_c = self.c_charge_max * q_max_ah

        # Combine with absolute current limits already in params
        i_dis_max = min(self.i_discharge_max, i_dis_c)
        i_chg_max = min(self.i_charge_max, i_chg_c)
        return i_dis_max, i_chg_max, q_max_ah

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        base = ctx.buses[self.bus].base

        # ---- command is ESS bus injection in pu (positive discharge) ----
        p_cmd_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        pmin, pmax = self.available_p_range_pu(ctx)
        p_cmd_pu = _clamp(p_cmd_pu, pmin, pmax)
        p_cmd_w = base.p_from_pu(p_cmd_pu)

        # ---- solve for current from target power using ECM ----
        soc = _clamp(self.soc, 0.0, 1.0)
        v_ocv = self._ocv(soc)
        v_th = v_ocv - self.vp
        r0 = max(self.r0, 1e-9)

        # p = (v_th - r0*i)*i = v_th*i - r0*i^2
        # r0*i^2 - v_th*i + p = 0
        a = r0
        b = -v_th
        c = p_cmd_w
        disc = b * b - 4.0 * a * c
        sat_power = 0.0
        if disc < 0.0:
            disc = 0.0
            sat_power = 1.0

        sqrt_disc = math.sqrt(disc)
        i_raw = (-b - sqrt_disc) / (2.0 * a)

        # current limits + ramp
        i_dis_max_eff, i_chg_max_eff, q_max_ah = self._effective_current_limits()

        # Keep the unconstrained current for limit diagnostics
        i_unlimited = i_raw

        # Apply charge/discharge current limits
        i_after_current_limit = _clamp(i_unlimited, -i_chg_max_eff, i_dis_max_eff)

        # Current-limit flags
        i_limit_tol_a = float(self.params.get("i_limit_hit_tol_a", 1.0e-6))

        discharge_current_limit_hit = (
            p_cmd_w > 0.0 and 
            (i_unlimited > i_dis_max_eff + i_limit_tol_a or i_after_current_limit >= i_dis_max_eff - i_limit_tol_a))

        charge_current_limit_hit = (
            p_cmd_w < 0.0 and
            (i_unlimited < -i_chg_max_eff - i_limit_tol_a or i_after_current_limit <= -i_chg_max_eff + i_limit_tol_a))

        current_limit_hit = discharge_current_limit_hit or charge_current_limit_hit

        # Apply current ramp limit
        di_allow = self.di_max * dt_s
        i_b = self.i_prev + _clamp(i_after_current_limit - self.i_prev, -di_allow, +di_allow)

        ramp_current_limit_hit = abs(i_b - i_after_current_limit) > i_limit_tol_a

        self.i_prev = i_b


        # C-rate for metrics
        c_rate = i_b / max(q_max_ah, 1e-9)  # signed: + discharge, - charge

        # polarization voltage update
        tau = max(self.tau_p, 1e-6)
        self.vp += dt_s * (-(self.vp / tau) + (self.rp / tau) * i_b)

        v_b = v_ocv - r0 * i_b - self.vp
        p_b_w = v_b * i_b

        # internal losses
        p_r0 = (i_b * i_b) * r0
        p_rp = (self.vp * self.vp) / max(self.rp, 1e-9)
        p_loss_int = p_r0 + p_rp

        # SoC update
        q_max = max(self.soh, 1e-6) * self.q_nom_c
        if i_b >= 0.0:
            soc_dot = -i_b / q_max
        else:
            soc_dot = -(self.eta_c * i_b) / q_max  # i_b negative -> soc_dot positive
        self.soc = _clamp(self.soc + dt_s * soc_dot, self.soc_min, self.soc_max)

        # Battery injects p_b_w on ESS bus
        injections = [BusInjection(bus=self.bus, p_w=p_b_w)]
        metrics = {
            "p_cmd_pu": p_cmd_pu,
            "p_bus_w": p_b_w,
            "p_bus_pu": base.p_to_pu(p_b_w),
            "soc": self.soc,
            "soh": self.soh,
            "v_ocv_v": v_ocv,
            "v_b_v": v_b,
            "i_b_a": i_b,
            "vp_v": self.vp,
            "p_loss_int_w": p_loss_int,
            "p_r0_w": p_r0,
            "p_rp_w": p_rp,
            "sat_power": sat_power,
            "c_rate": c_rate,
            "c_rate_abs": abs(c_rate),
            "q_max_ah": q_max_ah,
            "i_dis_max_eff_a": i_dis_max_eff,
            "i_chg_max_eff_a": i_chg_max_eff,
            "i_unlimited_a": i_unlimited,
            "i_after_current_limit_a": i_after_current_limit,
            "current_limit_hit": 1.0 if current_limit_hit else 0.0,
            "discharge_current_limit_hit": 1.0 if discharge_current_limit_hit else 0.0,
            "charge_current_limit_hit": 1.0 if charge_current_limit_hit else 0.0,
            "ramp_current_limit_hit": 1.0 if ramp_current_limit_hit else 0.0,
        }
        return StepResult(injections=injections, metrics=metrics)