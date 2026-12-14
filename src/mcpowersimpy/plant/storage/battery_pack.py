"""Battery pack with a first-order Thevenin equivalent circuit (v1 contract; D4.2 Sec. 4.5).

Port ``dc``. Battery current i > 0 discharges; battery power p_b = -P_dc. With the states at the
start of the step (SoC s, polarization voltage v_p, SoH h, temperature T)
(``docs/modules/battery_pack.md``):

    v_oc(s) = v_min + (v_max - v_min) s        (general linear law, v_min_v, v_max_v), or a CSV
    v_b = v_oc(s) - r0 i - v_p,      p_b = v_b i = (v_oc - v_p) i - r0 i^2
    i   = ((v_oc - v_p) - sqrt((v_oc - v_p)^2 - 4 r0 p_b)) / (2 r0)
    i_eff = i (i >= 0, discharge),  eta_c i (i < 0, charge)        (charge reaching the SoC)
    P_int = v_oc i_eff - P_C,  P_C = v_p (i - v_p / r_p)   (power into the RC capacitor)
    P_loss = P_dc + P_int = r0 i^2 + v_p^2 / r_p + (1 - eta_c) v_oc |i| [i < 0] >= 0

The last term (WP8) is the charge-efficiency (coulombic) loss: on charge the SoC rises by
eta_c of the charge, so only v_oc i_eff enters the chemical store; until WP7 P_int booked
v_oc i and the closure omitted that part. Only the booking changed: SoC, current, terminal
power, polarization, temperature (the thermal model keeps the ohmic loss) and SoH are as before.
Channels ``P_ocv_W`` = v_oc i_eff and ``P_eta_c_W`` = (1 - eta_c) v_oc |i| on charge.

State update (v_p explicit Euler as in the reference model; T exact):

    v_p <- v_p + dt (-v_p / tau_p + r_p i / tau_p)
    s   <- clip(s - dt eta i / (3600 h Q_nom), soc_min, soc_max),  eta = 1 (i >= 0), eta_c (i < 0)
    T   <- T_amb + R_th P_loss + (T - T_amb - R_th P_loss) exp(-dt / (R_th C_th))  (``thermal``)
    h   <- 1 - B(r, T) (Ah_eq + dAh)^z,  Ah_eq = ((1 - h) / B)^(1/z)               (``soh_model``)

with the life model of Wang et al. (2011), B(r, T) = A(r) exp((-E_a + b r) / (R T)), evaluated
at cell level (HES background note): r = i / Q_nom is the pack C-rate, equal to the cell C-rate,
and dAh = r C_cell dt / 3600 the cell Ah-throughput of a discharge step (no ageing on charge).
The constants are for LiFePO4 cells and must be refitted for other chemistries.

Current limits (magnitudes), with C-rates on the nominal capacity (D4.2 r = I_b / C_nom):

    I_dis,max = f(T) min(i_discharge_max_a, rho+(s) Q_nom, (v_oc - v_p - v_b,min) / r0)
    I_chg,max = f(T) min(i_charge_max_a,    rho-(s) Q_nom, (v_b,max - v_oc + v_p) / r0)
    rho+(s) = r_max ((1 - D+) + D+ x),  rho-(s) = r_min (1 - D- x),  x = (s - s_min)/(s_max - s_min)

(PWL C-rate envelope of the HES note with reduction factors D+ and D- (``c_rate_envelope``;
default 0, flat); f(T) temperature derating table (default 1); terminal-voltage window
[v_b,min, v_b,max] (default none), the battery-side CV taper of D4.2 at L1.)

Window of p_b for one step: static p_min_pu, p_max_pu; no discharge at soc_min, no charge at
soc_max; current limits through p(I) = (v_oc - v_p - r0 I) I; current ramp i_prev +- di_max dt.
Modes ``P``, ``Vdc``, ``off``.

ECM parameters (``ecm``, ``plant/storage/ecm.py``): constant r0, r_p, tau_p (default) or a cell
law R0, R1, C1 (SOH, T, SOC) scaled to the pack, evaluated once per step at the start-of-step
SOH, temperature (thermal state, else ``soh_model.temperature_c``, else 25 degC) and SoC; all
equations above use these values.

Change from the reference model: the terminal voltage uses v_p at the start of the step, so the terminal power
equals the solved port power (the reference model used the updated v_p, which left a bus residual).
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
from mcpowersimpy.plant.storage.ecm import EcmSpec, EcmValues, build_ecm

R_GAS = 8.314  # J/(mol K)
ECM_T_DEFAULT_C = 25.0  # temperature of the ECM law without a thermal or life model
T_ZERO_C = 273.15


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class OcvCsv(_Strict):
    type: Literal["csv"]
    file: DataFile
    soc_col: str = "soc"
    ocv_col: str = "ocv_v"


class CRateEnvelope(_Strict):
    """PWL C-rate envelope (HES note): reduction of the discharge C-rate at s_min (D+) and of the
    charge C-rate at s_max (D-), linear in SoC."""

    delta_discharge: float = Field(0.0, ge=0.0, lt=1.0)
    delta_charge: float = Field(0.0, ge=0.0, lt=1.0)


class Thermal(_Strict):
    """Lumped thermal state C_th dT/dt = P_loss - (T - T_amb) / R_th (D4.2 Sec. 4.5)."""

    c_th_j_per_k: float = Field(gt=0.0)
    r_th_k_per_w: float = Field(gt=0.0)
    t_amb_c: float = 25.0
    t_init_c: float | None = None
    # Current derating [[T in degC, factor in [0, 1]], ...]; linear, end values held.
    derating: list[tuple[float, Annotated[float, Field(ge=0.0, le=1.0)]]] | None = None


class SohWang2011(_Strict):
    """Capacity-fade law of Wang et al. (2011), LiFePO4 cells; refit for other chemistries.

    dC_loss = A(r) exp((-E_a + b r) / (R T)) Ah^z (per unit), Ah the cell Ah-throughput of
    discharge, r the C-rate. ``a_points`` [[r, A], ...] (A in per unit, i.e. the published
    percent values / 100; the source's Table 3 names this factor B) is required. A(r) need not
    be monotonic; it is interpolated linearly and held outside the table.
    """

    type: Literal["wang2011"]
    a_points: list[tuple[float, float]] | None = Field(None, min_length=1)
    a_points_file: DataFile | None = None  # CSV columns c_rate, a_pu
    ea_j_per_mol: float = Field(31_700.0, gt=0.0)
    b_j_per_mol: float = 370.3
    z: float = Field(0.55, gt=0.0, le=1.0)
    cell_capacity_ah: float = Field(2.0, gt=0.0)
    temperature_c: float = 25.0  # used without a thermal model

    @model_validator(mode="after")
    def _points(self) -> SohWang2011:
        if (self.a_points is None) == (self.a_points_file is None):
            raise ValueError("give exactly one of a_points or a_points_file")
        if self.a_points is not None and any(a <= 0.0 for _, a in self.a_points):
            raise ValueError("a_points: A must be positive")
        return self

    def resolved(self, provenance: list) -> SohWang2011:
        """Copy with ``a_points`` read from ``a_points_file`` (CSV columns c_rate, a_pu)."""
        if self.a_points_file is None:
            return self
        path = Path(self.a_points_file)
        register_provenance(provenance, path, kind="battery_life_model")
        with path.open("r", encoding="utf-8") as f:
            pts = [(float(r["c_rate"]), float(r["a_pu"])) for r in csv.DictReader(f)]
        if not pts or any(a <= 0.0 for _, a in pts):
            raise ValueError(f"{path}: need rows with positive a_pu")
        return self.model_copy(update={"a_points": pts})


class BatteryPackParams(_Strict):
    soc_init: float = Field(0.5, ge=0.0, le=1.0)
    soh_init: float = Field(1.0, gt=0.0, le=1.0)
    vp_init_v: float = 0.0
    i_init_a: float = 0.0
    q_nom_ah: float = Field(1000.0, gt=0.0)
    # Nominal pack voltage (datasheet) for E_nom = Q_nom V_nom; default OCV(SoC = 0.5) (WP5).
    v_nom_v: float | None = Field(None, gt=0.0)
    eta_c: float = Field(0.98, gt=0.0, le=1.0)
    soc_min: float = Field(0.05, ge=0.0, le=1.0)
    soc_max: float = Field(0.95, ge=0.0, le=1.0)
    i_discharge_max_a: float = Field(2000.0, ge=0.0)
    i_charge_max_a: float = Field(2000.0, ge=0.0)
    di_max_a_per_s: float = Field(1.0e9, ge=0.0)
    c_discharge_max: float = Field(10.0, ge=0.0)
    c_charge_max: float = Field(10.0, ge=0.0)
    c_rate_envelope: CRateEnvelope | None = None
    r0_ohm: float = Field(0.02, gt=0.0)
    rp_ohm: float = Field(0.02, gt=0.0)
    tau_p_s: float = Field(20.0, gt=0.0)
    p_max_pu: float = Field(0.3, ge=0.0)
    p_min_pu: float = Field(-0.3, le=0.0)
    ocv: OcvCsv | None = None
    v_min_v: float = Field(700.0, gt=0.0)
    v_max_v: float = Field(900.0, gt=0.0)
    v_term_min_v: float | None = Field(None, gt=0.0)
    v_term_max_v: float | None = Field(None, gt=0.0)
    thermal: Thermal | None = None
    soh_model: SohWang2011 | None = None
    # ECM parameter law (None or constant: r0_ohm, rp_ohm, tau_p_s above).
    ecm: EcmSpec | None = None
    i_limit_hit_tol_a: float = Field(1.0e-6, ge=0.0)

    @model_validator(mode="after")
    def _checks(self) -> BatteryPackParams:
        if self.soc_min >= self.soc_max:
            raise ValueError("soc_min must be below soc_max")
        if self.v_min_v > self.v_max_v:
            raise ValueError("v_min_v exceeds v_max_v")
        if (
            self.v_term_min_v is not None
            and self.v_term_max_v is not None
            and self.v_term_min_v >= self.v_term_max_v
        ):
            raise ValueError("v_term_min_v must be below v_term_max_v")
        if getattr(self.ecm, "type", "constant") != "constant":
            given = sorted({"r0_ohm", "rp_ohm", "tau_p_s"} & self.model_fields_set)
            if given:
                raise ValueError(f"ecm {self.ecm.type} replaces {given}: give one, not both")  # type: ignore[union-attr]
        return self


BASE_CHANNELS = (
    "soc",
    "soh",
    "V_ocv_V",
    "v_ocv_pu",
    "V_b_V",
    "v_b_pu",
    "I_b_A",
    "vp_V",
    "P_r0_W",
    "P_rp_W",
    "P_ocv_W",
    "P_eta_c_W",
    "P_cap_W",
    "c_rate",
    "I_dis_max_A",
    "I_chg_max_A",
    "flag_current_limit",
    "flag_ramp_limit",
    "flag_soc_limit",
    "flag_v_window_limit",
)


@register_unit(BatteryPackParams)
class BatteryPack(PlantUnit):
    category = Category.STORAGE
    rating_port = "dc"
    ports = (PortSpec("dc", PortKind.DC),)
    modes = frozenset({Mode.P, Mode.VDC, Mode.OFF})
    default_mode = Mode.P
    kpi_channels = ("soc", "soh")
    extra_channels = BASE_CHANNELS

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = BatteryPackParams.model_validate(self.params)
        if c.soh_model is not None:
            c.soh_model = c.soh_model.resolved(self.provenance)
        self.soc, self.soh, self.vp, self.i_prev = c.soc_init, c.soh_init, c.vp_init_v, c.i_init_a
        th = c.thermal
        self.temp_c = (th.t_init_c if th.t_init_c is not None else th.t_amb_c) if th else math.nan
        self.ah_cell = 0.0
        extra = list(BASE_CHANNELS)
        if c.c_rate_envelope is not None:
            extra += ["r_dis_max", "r_chg_max"]
        if th is not None:
            extra += ["T_C", "f_derating", "flag_temp_limit"]
        if c.soh_model is not None:
            extra += ["Ah_cell_throughput_Ah"]
        self._ecm_const = EcmValues(c.r0_ohm, c.rp_ohm, c.tau_p_s)
        self._ecm = build_ecm(c.ecm, self._ecm_const, self.provenance)
        self._ecm_key: tuple[float, float, float] | None = None
        self._ecm_val = self._ecm_const
        if self._ecm.kind != "constant":  # per instance: only with an ECM law
            extra += ["r0_ohm", "rp_ohm", "tau_p_s", "ecm_clamped"]
        self.extra_channels = tuple(extra)  # type: ignore[misc]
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

    def ecm_temperature_c(self) -> float:
        """Temperature of the ECM law: thermal state, else the life model's, else 25 degC."""
        c = self.cfg
        if c.thermal is not None:
            return self.temp_c
        if c.soh_model is not None:
            return c.soh_model.temperature_c
        return ECM_T_DEFAULT_C

    def _ecm_now(self) -> EcmValues:
        """ECM parameters at the present (start-of-step) SOH, T and SoC; constant by default."""
        if self._ecm.kind == "constant":
            return self._ecm_const
        key = (self.soh, self.ecm_temperature_c(), self.soc)
        if key != self._ecm_key:
            self._ecm_key, self._ecm_val = key, self._ecm.at(*key)
        return self._ecm_val

    def ratings(self, buses):  # type: ignore[override]
        """Base window and ramp plus the nominal capacity: Q_nom (Ah), the 1 C current
        I_1C = Q_nom / 1 h, V_nom (parameter ``v_nom_v``, datasheet nominal; default
        OCV(SoC = 0.5)) and E_nom = Q_nom V_nom (Wh) with its basis, and the current limits."""
        out = super().ratings(buses)
        c = self.cfg
        v_nom = c.v_nom_v if c.v_nom_v is not None else self.ocv_v(0.5)
        out.update(
            {
                "q_nom_ah": c.q_nom_ah,
                "soc_init": c.soc_init,
                "soh_init": c.soh_init,
                "ocv_points": self.ocv_points(),
                "i_1c_a": c.q_nom_ah,
                "v_nom_v": v_nom,
                "e_nom_wh": c.q_nom_ah * v_nom,
                "e_nom_basis": "v_nom_v" if c.v_nom_v is not None else "ocv_0.5",
                "i_discharge_max_a": c.i_discharge_max_a,
                "i_charge_max_a": c.i_charge_max_a,
            }
        )
        if c.ecm is not None and c.ecm.type != "constant":
            e = self._ecm_now()
            out["ecm"] = {  # type: ignore[assignment]
                "type": c.ecm.type,
                "n_series": c.ecm.n_series,
                "n_parallel": c.ecm.n_parallel,
                "initial": {"r0_ohm": e.r0_ohm, "rp_ohm": e.rp_ohm, "tau_p_s": e.tau_p_s},
            }
        return out

    def ocv_points(self) -> list[list[float]]:
        """OCV curve as (SoC, V) breakpoints of the piecewise-linear interpolation (run record;
        the KPI book integrates it for the stored energy)."""
        if self._ocv_x is not None:
            return [[float(x), float(y)] for x, y in zip(self._ocv_x, self._ocv_y, strict=True)]
        return [[0.0, float(self.cfg.v_min_v)], [1.0, float(self.cfg.v_max_v)]]

    def ocv_v(self, soc: float) -> float:
        soc = clamp(soc, 0.0, 1.0)
        if self._ocv_x is not None:
            return float(np.interp(soc, self._ocv_x, self._ocv_y))
        return self.cfg.v_min_v + (self.cfg.v_max_v - self.cfg.v_min_v) * soc

    def v_th(self) -> float:
        return self.ocv_v(self.soc) - self.vp

    def power_of_current(self, i: float) -> float:
        return (self.v_th() - self._ecm_now().r0_ohm * i) * i

    def current_of_power(self, p_b: float) -> float:
        r0, vth = self._ecm_now().r0_ohm, self.v_th()
        disc = max(0.0, vth * vth - 4.0 * r0 * p_b)
        return (vth - math.sqrt(disc)) / (2.0 * r0)

    # -- limits --------------------------------------------------------------------------------

    def c_rate_limits(self) -> tuple[float, float]:
        """(rho+, rho-): admissible discharge and charge C-rates at the present SoC."""
        c = self.cfg
        env = c.c_rate_envelope
        if env is None:
            return c.c_discharge_max, c.c_charge_max
        x = clamp((self.soc - c.soc_min) / (c.soc_max - c.soc_min), 0.0, 1.0)
        rho_dis = c.c_discharge_max * ((1.0 - env.delta_discharge) + env.delta_discharge * x)
        rho_chg = c.c_charge_max * (1.0 - env.delta_charge * x)
        return rho_dis, rho_chg

    def derating(self) -> float:
        th = self.cfg.thermal
        if th is None or not th.derating:
            return 1.0
        pts = sorted(th.derating)
        return float(np.interp(self.temp_c, [p[0] for p in pts], [p[1] for p in pts]))

    def voltage_window_limits(self) -> tuple[float, float]:
        """Current magnitudes that keep v_b inside [v_term_min_v, v_term_max_v]."""
        c = self.cfg
        vth, r0 = self.v_th(), self._ecm_now().r0_ohm
        i_dis = math.inf if c.v_term_min_v is None else max(0.0, (vth - c.v_term_min_v) / r0)
        i_chg = math.inf if c.v_term_max_v is None else max(0.0, (c.v_term_max_v - vth) / r0)
        return i_dis, i_chg

    def current_limits(self) -> tuple[float, float]:
        """(I_dis,max, I_chg,max) from the current, C-rate, voltage-window and thermal limits."""
        c = self.cfg
        rho_dis, rho_chg = self.c_rate_limits()
        v_dis, v_chg = self.voltage_window_limits()
        f = self.derating()
        return (
            f * min(c.i_discharge_max_a, rho_dis * c.q_nom_ah, v_dis),
            f * min(c.i_charge_max_a, rho_chg * c.q_nom_ah, v_chg),
        )

    def power_range_w(self, ctx: StepContext) -> tuple[float, float]:
        """Battery power range p_b from the power, SoC and current limits, without the current
        ramp (reference-model ``available_p_range_pu``; used by supervisors)."""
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
        p_cap = self.vp * (i - self.vp / self._ecm_now().rp_ohm)
        return self.ocv_v(self.soc) * self.i_eff(i) - p_cap

    def i_eff(self, i: float) -> float:
        """Current that changes the SoC: i on discharge, eta_c i on charge (WP8 booking)."""
        return i if i >= 0.0 else self.cfg.eta_c * i

    # -- state laws ----------------------------------------------------------------------------

    @staticmethod
    def thermal_step(t_c: float, p_loss_w: float, th: Thermal, dt_s: float) -> float:
        t_ss = th.t_amb_c + th.r_th_k_per_w * p_loss_w
        return t_ss + (t_c - t_ss) * math.exp(-dt_s / (th.r_th_k_per_w * th.c_th_j_per_k))

    @staticmethod
    def wang_b(m: SohWang2011, c_rate: float, t_c: float) -> float:
        pts = sorted(m.a_points)
        a = float(np.interp(c_rate, [p[0] for p in pts], [p[1] for p in pts]))
        return a * math.exp((-m.ea_j_per_mol + m.b_j_per_mol * c_rate) / (R_GAS * (t_c + T_ZERO_C)))

    @staticmethod
    def soh_step(
        h: float, c_rate: float, t_c: float, m: SohWang2011, dt_s: float
    ) -> tuple[float, float]:
        """(h, dAh): one discharge step of the life law in equivalent-throughput form."""
        if c_rate <= 0.0:
            return h, 0.0
        b = BatteryPack.wang_b(m, c_rate, t_c)
        dah = c_rate * m.cell_capacity_ah * dt_s / 3600.0
        loss = max(0.0, 1.0 - h)
        ah_eq = (loss / b) ** (1.0 / m.z) if loss > 0.0 else 0.0
        return 1.0 - b * (ah_eq + dah) ** m.z, dah

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        e = self._ecm_now()
        r0, rp, tau = e.r0_ohm, e.rp_ohm, e.tau_p_s
        bus = self.bus_of(ctx, "dc")
        p_b = -flows["dc"].p_w
        i = self.current_of_power(p_b)
        ocv, vp0 = self.ocv_v(self.soc), self.vp
        i_dis, i_chg = self.current_limits()
        tol = c.i_limit_hit_tol_a
        d = ramp_span(c.di_max_a_per_s, ctx.ramp_dt_s)
        v_b = ocv - r0 * i - vp0
        v_dis, v_chg = self.voltage_window_limits()
        rho_dis, rho_chg = self.c_rate_limits()
        soc_gate = (p_b >= 0.0 and self.soc <= c.soc_min + 1e-6) or (
            p_b <= 0.0 and self.soc >= c.soc_max - 1e-6
        )
        env_bind = c.c_rate_envelope is not None and (
            (i > 0.0 and i >= rho_dis * c.q_nom_ah - tol)
            or (i < 0.0 and -i >= rho_chg * c.q_nom_ah - tol)
        )
        p_loss = r0 * i * i + vp0 * vp0 / rp
        extra = {
            "V_ocv_V": ocv,
            "v_ocv_pu": ocv / bus.base.v_base_v,
            "V_b_V": v_b,
            "v_b_pu": v_b / bus.base.v_base_v,
            "I_b_A": i,
            "P_r0_W": r0 * i * i,
            "P_rp_W": vp0 * vp0 / rp,
            "P_ocv_W": ocv * self.i_eff(i),
            "P_eta_c_W": ocv * (self.i_eff(i) - i),
            "P_cap_W": vp0 * (i - vp0 / rp),
            "c_rate": i / c.q_nom_ah,
            "I_dis_max_A": i_dis,
            "I_chg_max_A": i_chg,
            "flag_current_limit": float(
                (p_b > 0.0 and i >= i_dis - tol) or (p_b < 0.0 and i <= -i_chg + tol)
            ),
            "flag_ramp_limit": float(abs(i - self.i_prev) >= d - tol and d < 1.0e8),
            "flag_soc_limit": float(soc_gate or env_bind),
            "flag_v_window_limit": float(
                (i > 0.0 and i >= v_dis - tol) or (i < 0.0 and -i >= v_chg - tol)
            ),
        }
        if c.c_rate_envelope is not None:
            extra.update({"r_dis_max": rho_dis, "r_chg_max": rho_chg})
        if c.thermal is not None:
            f = self.derating()
            extra.update({"T_C": self.temp_c, "f_derating": f, "flag_temp_limit": float(f < 1.0)})
        if self._ecm.kind != "constant":
            extra.update(
                {"r0_ohm": r0, "rp_ohm": rp, "tau_p_s": tau, "ecm_clamped": float(e.clamped)}
            )
        ports_before = port_metrics(self, flows, ctx)
        # State update.
        self.vp += dt_s * (-(vp0 / tau) + (rp / tau) * i)
        q = max(self.soh, 1e-6) * c.q_nom_ah * 3600.0
        soc_dot = -i / q if i >= 0.0 else -(c.eta_c * i) / q
        self.soc = clamp(self.soc + dt_s * soc_dot, c.soc_min, c.soc_max)
        if c.soh_model is not None:
            t_c = self.temp_c if c.thermal is not None else c.soh_model.temperature_c
            self.soh, dah = self.soh_step(self.soh, i / c.q_nom_ah, t_c, c.soh_model, dt_s)
            self.ah_cell += dah
            extra["Ah_cell_throughput_Ah"] = self.ah_cell
        if c.thermal is not None:
            self.temp_c = self.thermal_step(self.temp_c, p_loss, c.thermal, dt_s)
        self.i_prev = i
        extra.update({"soc": self.soc, "soh": self.soh, "vp_V": self.vp})
        return self.finish_metrics(ctx, flows, extra, ports_before)
