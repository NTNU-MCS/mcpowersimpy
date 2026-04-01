from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import csv
import math
from typing import Dict, Any, List, Tuple

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.efficiency import build_efficiency_model, ConstantEfficiency
from mcpowersimpy.core.resources import resolve_data_path, register_provenance


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass
class Pwl1D:
    """Simple piecewise-linear function y(x) with clamping."""
    xs: List[float]
    ys: List[float]

    def __call__(self, x: float) -> float:
        if not self.xs:
            raise ValueError("Empty PWL curve")
        x = float(x)
        if x <= self.xs[0]:
            return float(self.ys[0])
        if x >= self.xs[-1]:
            return float(self.ys[-1])

        # find interval
        for i in range(len(self.xs) - 1):
            x0, x1 = self.xs[i], self.xs[i + 1]
            if x0 <= x <= x1:
                y0, y1 = self.ys[i], self.ys[i + 1]
                a = (x - x0) / (x1 - x0)
                return float(y0 + a * (y1 - y0))
        return float(self.ys[-1])


class BESSSystem(Unit):
    """
    BESS (battery + non-isolated LVDC interface) as one system-level unit.

    This implementation follows the same modeling structure used in STEESMAT D4.2:
      - Battery: SoC dynamics + OCV(s) + Thevenin 1-RC terminal model + internal losses
      - DC-Hub/BESS interface: bidirectional power transfer with net efficiency η_hub and loss accounting

    References / provenance:
      - Equations are aligned with D4.2 Chapter 4.5 (battery) and Chapter 4.3.1 (DC-Hub BESS interface).

    Sign conventions (consistent with mcpowersimpy buses):
      - Bus injection +P_w means BESS supplies LVDC
      - Bus injection -P_w means BESS absorbs power from LVDC (charging)

    Setpoint:
      - ctx.setpoints_pu[self.name] is interpreted as desired LVDC bus injection p_pu
        (positive discharge to LVDC, negative charging from LVDC), on the connected bus base.

    Battery current convention:
      - i_b > 0 : discharge (battery -> converter -> LVDC)
      - i_b < 0 : charge   (LVDC -> converter -> battery)
    """

    def initialize(self, ctx: SimulationContext) -> None:
        # ---- state ----
        self.soc = float(self.params.get("soc_init", 0.5))  # s in [0,1]
        self.soh = float(self.params.get("soh_init", 1.0))  # h in (0,1]
        self.vp = float(self.params.get("vp_init_v", 0.0))  # polarization voltage [V]
        self.i_prev = float(self.params.get("i_init_a", 0.0))
        self.v_ocv = float(self.params.get("v_ocv_init_v", 0.0))  # cache
        self.v_b = float(self.params.get("v_b_init_v", self.params.get("v_nom_v", 800.0)))

        # ---- battery nominal capacity ----
        # Use Ah in config, convert to Coulomb for SoC update
        q_nom_ah = float(self.params.get("q_nom_ah", 1000.0))      # [Ah]
        self.q_nom_c = q_nom_ah * 3600.0                           # [C]
        self.eta_c = float(self.params.get("eta_c", 0.98))         # coulombic charge efficiency (0.97-0.99 typical)

        # ---- limits ----
        self.soc_min = float(self.params.get("soc_min", 0.05))
        self.soc_max = float(self.params.get("soc_max", 0.95))
        self.i_discharge_max = float(self.params.get("i_discharge_max_a", 2000.0))  # +A
        self.i_charge_max = float(self.params.get("i_charge_max_a", 2000.0))        # magnitude; charge uses -A
        self.di_max = float(self.params.get("di_max_a_per_s", 1e9))                 # ramp limit

        # ---- electrical parameters (Thevenin 1-RC) ----
        # v_b = v_ocv(s) - r0*i_b - v_p
        # v_p_dot = -(1/tau_p) v_p + (r_p/tau_p) i_b
        self.r0 = float(self.params.get("r0_ohm", 0.02))
        self.rp = float(self.params.get("rp_ohm", 0.02))
        self.tau_p = float(self.params.get("tau_p_s", 20.0))

        # ---- OCV curve ----
        self.ocv_curve = None
        ocv_cfg = self.params.get("ocv", None)
        if isinstance(ocv_cfg, dict) and ocv_cfg.get("type") == "csv":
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
            # default linear OCV(s) (same form as D4.2)
            self.v_min = float(self.params.get("v_min_v", 700.0))
            self.v_max = float(self.params.get("v_max_v", 900.0))

        # ---- DC-Hub efficiency model (η_hub) ----
        # Interpret efficiency load as |P_bus| / P_rated.
        self.p_rated_w = float(self.params.get("p_rated_w", 200_000.0))
        eff_cfg = self.params.get("efficiency", None)
        if isinstance(eff_cfg, dict):
            self._eff = build_efficiency_model(eff_cfg, base_dir=ctx.base_dir, provenance_list=ctx.provenance)
        elif "eta" in self.params:
            self._eff = ConstantEfficiency(float(self.params.get("eta", 0.98)))
        else:
            self._eff = ConstantEfficiency(0.98)

    # ---- helpers ----
    def _ocv(self, soc: float) -> float:
        soc = _clamp(soc, 0.0, 1.0)
        if self.ocv_curve is not None:
            return float(self.ocv_curve(soc))
        return float(self.v_min + (self.v_max - self.v_min) * soc)

    def available_p_range_pu(self, ctx: SimulationContext) -> Tuple[float, float]:
        """
        Optional dispatch hook:
          return (p_min_pu, p_max_pu) for bus injection on this unit's bus.
          p_min_pu < 0 (charging), p_max_pu > 0 (discharging)
        """
        base = ctx.buses[self.bus].base
        p_max = float(self.params.get("p_max_pu", 0.2))
        p_min = float(self.params.get("p_min_pu", -0.2))

        # simple SoC gating
        if self.soc <= self.soc_min + 1e-6:
            p_max = 0.0
        if self.soc >= self.soc_max - 1e-6:
            p_min = 0.0

        # convert to (pu) as-is; caller uses bus base already
        return (p_min, p_max)

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        base = ctx.buses[self.bus].base

        # ---- requested LVDC bus injection (pu -> W) ----
        p_cmd_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        p_min_pu, p_max_pu = self.available_p_range_pu(ctx)
        p_cmd_pu = _clamp(p_cmd_pu, p_min_pu, p_max_pu)
        p_bus_cmd_w = base.p_from_pu(p_cmd_pu)

        # ---- DC-Hub efficiency as function of load fraction ----
        load_pu = abs(p_bus_cmd_w) / max(self.p_rated_w, 1e-6)
        eta_hub = float(self._eff.eta(load_pu))

        # ---- translate bus power request -> battery terminal power target ----
        # Discharge: P_bus = eta * P_bat  => P_bat = P_bus/eta
        # Charge:    P_bus = P_bat/eta   => P_bat = P_bus*eta   (P_bus negative)
        if p_bus_cmd_w >= 0.0:
            p_bat_tgt_w = p_bus_cmd_w / eta_hub
        else:
            p_bat_tgt_w = p_bus_cmd_w * eta_hub  # negative

        # ---- battery electrical solve (Thevenin 1-RC) ----
        soc = _clamp(self.soc, 0.0, 1.0)
        v_ocv = self._ocv(soc)
        v_th = v_ocv - self.vp  # "open circuit minus polarization"
        r0 = max(self.r0, 1e-9)

        # Solve: P = (v_th - r0*I) * I = v_th I - r0 I^2
        # => r0 I^2 - v_th I + P = 0
        a = r0
        b = -v_th
        c = p_bat_tgt_w

        disc = b * b - 4.0 * a * c

        # If disc < 0, requested discharge power too high -> clamp to max feasible at this v_th,r0
        saturated_power = 0.0
        if disc < 0.0:
            disc = 0.0
            saturated_power = 1.0

        sqrt_disc = math.sqrt(disc)
        # choose the "minus" root (gives reasonable current for small r0)
        i_raw = (-b - sqrt_disc) / (2.0 * a)

        # apply current limits
        i_raw = _clamp(i_raw, -self.i_charge_max, self.i_discharge_max)

        # apply ramp limit
        di_allow = self.di_max * dt_s
        i_b = self.i_prev + _clamp(i_raw - self.i_prev, -di_allow, +di_allow)
        self.i_prev = i_b

        # update polarization voltage
        tau = max(self.tau_p, 1e-6)
        self.vp += dt_s * (-(self.vp / tau) + (self.rp / tau) * i_b)

        # terminal voltage and power
        v_b = v_ocv - r0 * i_b - self.vp
        p_bat_w = v_b * i_b  # positive discharge, negative charge

        # internal losses (as in D4.2)
        p_r0 = (i_b * i_b) * r0
        p_rp = (self.vp * self.vp) / max(self.rp, 1e-9)
        p_loss_int = p_r0 + p_rp

        # SoC update (D4.2 piecewise form)
        q_max = max(self.soh, 1e-6) * self.q_nom_c  # effective capacity [C]
        if i_b >= 0.0:  # discharge
            soc_dot = -i_b / q_max
        else:           # charge
            soc_dot = -(self.eta_c * i_b) / q_max  # i_b negative => soc_dot positive
        soc_new = self.soc + dt_s * soc_dot
        self.soc = _clamp(soc_new, self.soc_min, self.soc_max)

        # compute actual bus-side power consistent with hub efficiency
        if p_bat_w >= 0.0:
            p_bus_w = eta_hub * p_bat_w
        else:
            p_bus_w = p_bat_w / max(eta_hub, 1e-6)  # more negative magnitude

        #p_loss_hub = abs(p_bus_w) - abs(p_bat_w)
        p_loss_hub = p_bat_w - p_bus_w

        # cache
        self.v_ocv = v_ocv
        self.v_b = v_b

        injections = [BusInjection(bus=self.bus, p_w=p_bus_w)]

        metrics = {
            # setpoint + achieved powers
            "p_cmd_pu": p_cmd_pu,
            "p_bus_w": p_bus_w,
            "p_bus_pu": base.p_to_pu(p_bus_w),

            "p_bat_w": p_bat_w,
            "p_loss_hub_w": p_loss_hub,
            "eta_hub": eta_hub,

            # battery states
            "soc": self.soc,
            "soh": self.soh,
            "v_ocv_v": v_ocv,
            "v_b_v": v_b,
            "i_b_a": i_b,
            "vp_v": self.vp,

            # losses
            "p_loss_int_w": p_loss_int,
            "p_r0_w": p_r0,
            "p_rp_w": p_rp,

            # diagnostic
            "sat_power": saturated_power,
        }

        return StepResult(injections=injections, metrics=metrics)