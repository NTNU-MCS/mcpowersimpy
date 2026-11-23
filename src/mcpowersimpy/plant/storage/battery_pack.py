"""Battery pack with a first-order Thevenin equivalent circuit (v1 contract; D4.2 Sec. 4.5).

Port ``dc``. Battery current i > 0 discharges; battery power p_b = -P_dc. With the states at the
start of the step (SoC s, polarization voltage v_p) and OCV(s) from a CSV curve or linear in
[v_min_v, v_max_v] (``docs/modules/battery_pack.md``):

    v_b = OCV(s) - r0 i - v_p,      p_b = v_b i = (OCV - v_p) i - r0 i^2
    i   = ((OCV - v_p) - sqrt((OCV - v_p)^2 - 4 r0 p_b)) / (2 r0)
    P_int = OCV i - P_C,  P_C = v_p (i - v_p / r_p)   (power into the RC capacitor)
    P_loss = P_dc + P_int = r0 i^2 + v_p^2 / r_p >= 0

State update (explicit Euler, as v0.1):

    v_p <- v_p + dt (-v_p / tau_p + r_p i / tau_p)
    s   <- clip(s - dt i / Q,  soc_min, soc_max)   (i >= 0),  Q = SoH q_nom_ah 3600
    s   <- clip(s - dt eta_c i / Q, soc_min, soc_max)   (i < 0)

Window of p_b for one step: v0.1 available range (static p_min_pu, p_max_pu; no discharge at
soc_min, no charge at soc_max; C-rate and current limits through p(I) = (OCV - v_p - r0 I) I)
intersected with the current ramp i_prev +- di_max dt. Modes ``P``, ``Vdc``, ``off``.

Change from v0.1: the terminal voltage uses v_p at the start of the step, so the terminal power
equals the solved port power (v0.1 used the updated v_p, which left a bus residual).
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
    port_metrics,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.core.resources import register_provenance
from mcpowersimpy.plant.common import PlantUnit, clamp, ramp_span


class OcvCsv(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["csv"]
    file: DataFile
    soc_col: str = "soc"
    ocv_col: str = "ocv_v"


class BatteryPackParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    soc_init: float = Field(0.5, ge=0.0, le=1.0)
    soh_init: float = Field(1.0, gt=0.0, le=1.0)
    vp_init_v: float = 0.0
    i_init_a: float = 0.0
    q_nom_ah: float = Field(1000.0, gt=0.0)
    eta_c: float = Field(0.98, gt=0.0, le=1.0)
    soc_min: float = Field(0.05, ge=0.0, le=1.0)
    soc_max: float = Field(0.95, ge=0.0, le=1.0)
    i_discharge_max_a: float = Field(2000.0, ge=0.0)
    i_charge_max_a: float = Field(2000.0, ge=0.0)
    di_max_a_per_s: float = Field(1.0e9, ge=0.0)
    c_discharge_max: float = Field(10.0, ge=0.0)
    c_charge_max: float = Field(10.0, ge=0.0)
    r0_ohm: float = Field(0.02, gt=0.0)
    rp_ohm: float = Field(0.02, gt=0.0)
    tau_p_s: float = Field(20.0, gt=0.0)
    p_max_pu: float = Field(0.3, ge=0.0)
    p_min_pu: float = Field(-0.3, le=0.0)
    ocv: OcvCsv | None = None
    v_min_v: float = Field(700.0, gt=0.0)
    v_max_v: float = Field(900.0, gt=0.0)
    i_limit_hit_tol_a: float = Field(1.0e-6, ge=0.0)


@register_unit(BatteryPackParams)
class BatteryPack(PlantUnit):
    category = Category.STORAGE
    ports = (PortSpec("dc", PortKind.DC),)
    modes = frozenset({Mode.P, Mode.VDC, Mode.OFF})
    default_mode = Mode.P
    kpi_channels = ("soc", "soh")
    extra_channels = (
        "soc", "soh", "V_ocv_V", "V_b_V", "I_b_A", "vp_V", "P_r0_W", "P_rp_W", "P_ocv_W",
        "P_cap_W", "c_rate", "I_dis_max_A", "I_chg_max_A", "flag_current_limit",
        "flag_ramp_limit",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = BatteryPackParams.model_validate(self.params)
        self.soc, self.soh, self.vp, self.i_prev = c.soc_init, c.soh_init, c.vp_init_v, c.i_init_a
        self._ocv_x: np.ndarray | None = None
        if c.ocv is not None:
            path = Path(c.ocv.file)
            register_provenance(self.provenance, path, kind="battery_ocv_curve")
            xs, ys = [], []
            with path.open("r", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    xs.append(float(row[c.ocv.soc_col]))
                    ys.append(float(row[c.ocv.ocv_col]))
            order = np.argsort(xs, kind="stable")
            self._ocv_x = np.asarray(xs)[order]
            self._ocv_y = np.asarray(ys)[order]

    # -- equivalent circuit --------------------------------------------------------------------

    def ocv_v(self, soc: float) -> float:
        soc = clamp(soc, 0.0, 1.0)
        if self._ocv_x is not None:
            return float(np.interp(soc, self._ocv_x, self._ocv_y))
        return self.cfg.v_min_v + (self.cfg.v_max_v - self.cfg.v_min_v) * soc

    def v_th(self) -> float:
        return self.ocv_v(self.soc) - self.vp

    def power_of_current(self, i: float) -> float:
        return (self.v_th() - self.cfg.r0_ohm * i) * i

    def current_of_power(self, p_b: float) -> float:
        r0, vth = self.cfg.r0_ohm, self.v_th()
        disc = max(0.0, vth * vth - 4.0 * r0 * p_b)
        return (vth - math.sqrt(disc)) / (2.0 * r0)

    def current_limits(self) -> tuple[float, float]:
        """(I_dis,max, I_chg,max) from the current and C-rate limits (magnitudes)."""
        c = self.cfg
        q_ah = max(self.soh, 1e-6) * c.q_nom_ah
        return (min(c.i_discharge_max_a, c.c_discharge_max * q_ah),
                min(c.i_charge_max_a, c.c_charge_max * q_ah))

    def power_range_w(self, ctx: StepContext) -> tuple[float, float]:
        """Battery power range p_b from the power, SoC and current limits, without the current
        ramp (v0.1 ``available_p_range_pu``; used by supervisors)."""
        c = self.cfg
        s = self.bus_of(ctx, "dc").base.s_base_va
        pmin, pmax = c.p_min_pu * s, c.p_max_pu * s
        if self.soc <= c.soc_min + 1e-6:
            pmax = 0.0
        if self.soc >= c.soc_max - 1e-6:
            pmin = 0.0
        i_dis, i_chg = self.current_limits()
        pmax = min(pmax, max(0.0, self.power_of_current(i_dis)))
        pmin = max(pmin, min(0.0, self.power_of_current(-i_chg)))
        return pmin, pmax

    def window_w(self, ctx: StepContext) -> tuple[float, float]:
        """Admissible battery power p_b (discharge positive) for this step."""
        c = self.cfg
        pmin, pmax = self.power_range_w(ctx)
        i_dis, i_chg = self.current_limits()
        d = ramp_span(c.di_max_a_per_s, ctx.ramp_dt_s)
        i_lo = max(-i_chg, self.i_prev - d)
        i_hi = min(i_dis, self.i_prev + d)
        if i_lo <= i_hi:
            pmin = max(pmin, self.power_of_current(i_lo))
            pmax = min(pmax, self.power_of_current(i_hi))
        else:  # outside the current window: hold the reachable end
            i_near = i_hi if self.i_prev > i_dis else i_lo
            pmin = pmax = self.power_of_current(i_near)
        return min(pmin, pmax), pmax

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        lo, hi = self.window_w(ctx)
        return {"dc": PortCapability(-hi, -lo)}

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"dc": flow}

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        i = self.current_of_power(-flows["dc"].p_w)
        p_cap = self.vp * (i - self.vp / self.cfg.rp_ohm)
        return self.ocv_v(self.soc) * i - p_cap

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        p_b = -flows["dc"].p_w
        i = self.current_of_power(p_b)
        ocv, vp0 = self.ocv_v(self.soc), self.vp
        i_dis, i_chg = self.current_limits()
        tol = c.i_limit_hit_tol_a
        q_ah = max(self.soh, 1e-6) * c.q_nom_ah
        d = ramp_span(c.di_max_a_per_s, ctx.ramp_dt_s)
        extra = {
            "V_ocv_V": ocv,
            "V_b_V": ocv - c.r0_ohm * i - vp0,
            "I_b_A": i,
            "P_r0_W": c.r0_ohm * i * i,
            "P_rp_W": vp0 * vp0 / c.rp_ohm,
            "P_ocv_W": ocv * i,
            "P_cap_W": vp0 * (i - vp0 / c.rp_ohm),
            "c_rate": i / max(q_ah, 1e-9),
            "I_dis_max_A": i_dis,
            "I_chg_max_A": i_chg,
            "flag_current_limit": float((p_b > 0.0 and i >= i_dis - tol)
                                        or (p_b < 0.0 and i <= -i_chg + tol)),
            "flag_ramp_limit": float(abs(i - self.i_prev) >= d - tol and d < 1.0e8),
        }
        ports_before = port_metrics(self, flows, ctx)
        # State update (explicit Euler).
        self.vp += dt_s * (-(vp0 / c.tau_p_s) + (c.rp_ohm / c.tau_p_s) * i)
        q = max(self.soh, 1e-6) * c.q_nom_ah * 3600.0
        soc_dot = -i / q if i >= 0.0 else -(c.eta_c * i) / q
        self.soc = clamp(self.soc + dt_s * soc_dot, c.soc_min, c.soc_max)
        self.i_prev = i
        extra.update({"soc": self.soc, "soh": self.soh, "vp_V": self.vp})
        return self.finish_metrics(ctx, flows, extra, ports_before)
