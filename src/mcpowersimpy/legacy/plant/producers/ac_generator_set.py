from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.resources import register_provenance, resolve_data_path
from mcpowersimpy.core.units import BusInjection, StepResult, Unit


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _interp_with_optional_extrapolation(
    x: float,
    xs: np.ndarray,
    ys: np.ndarray,
    extrapolate_below_min: bool = False,
    extrapolate_above_max: bool = False,
) -> float:
    if len(xs) < 2:
        raise ValueError("interpolation requires at least two points")

    if x < xs[0]:
        if extrapolate_below_min:
            return float(ys[0] + (x - xs[0]) * (ys[1] - ys[0]) / (xs[1] - xs[0]))
        return float(ys[0])

    if x > xs[-1]:
        if extrapolate_above_max:
            return float(ys[-2] + (x - xs[-2]) * (ys[-1] - ys[-2]) / (xs[-1] - xs[-2]))
        return float(ys[-1])

    return float(np.interp(x, xs, ys))


class SfocModel:
    """Interface for SFOC models returning g/kWh."""

    def sfoc_g_per_kwh(self, load_pu: float, power_kw: float | None = None) -> float:
        raise NotImplementedError


@dataclass(frozen=True)
class ConstantSfoc(SfocModel):
    value_g_per_kwh: float

    def sfoc_g_per_kwh(self, load_pu: float, power_kw: float | None = None) -> float:
        return max(0.0, float(self.value_g_per_kwh))


@dataclass(frozen=True)
class LoadPuCsvSfoc(SfocModel):
    points: tuple[tuple[float, float], ...]
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False

    def sfoc_g_per_kwh(self, load_pu: float, power_kw: float | None = None) -> float:
        x = float(max(0.0, load_pu))
        xp = np.array([p[0] for p in self.points], dtype=float)
        yp = np.array([p[1] for p in self.points], dtype=float)
        return max(
            0.0,
            _interp_with_optional_extrapolation(
                x,
                xp,
                yp,
                self.extrapolate_below_min,
                self.extrapolate_above_max,
            ),
        )


@dataclass(frozen=True)
class PowerCsvSfoc(SfocModel):
    points_kw: tuple[tuple[float, float], ...]
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False

    def sfoc_g_per_kwh(self, load_pu: float, power_kw: float | None = None) -> float:
        if power_kw is None:
            raise ValueError("PowerCsvSfoc requires power_kw")
        x = float(max(0.0, power_kw))
        xp = np.array([p[0] for p in self.points_kw], dtype=float)
        yp = np.array([p[1] for p in self.points_kw], dtype=float)
        return max(
            0.0,
            _interp_with_optional_extrapolation(
                x,
                xp,
                yp,
                self.extrapolate_below_min,
                self.extrapolate_above_max,
            ),
        )


def _normalize_sfoc_value(value: float, unit: str) -> float:
    """
    Return SFOC in g/kWh.

    Accepted units:
      - g/kWh
      - kg/kWh
    """
    u = unit.strip().lower()

    if u in ("g/kwh", "g_per_kwh", "g_per_kw_h"):
        return float(value)

    if u in ("kg/kwh", "kg_per_kwh", "kg_per_kw_h"):
        return 1000.0 * float(value)

    raise ValueError(f"Unsupported SFOC unit '{unit}'. Use g/kWh or kg/kWh.")


def _load_csv_points(
    file_path: str,
    base_dir: Path,
    provenance_list: list[dict[str, Any]],
    x_col: str,
    y_col: str,
    x_scale: float,
    sfoc_unit: str,
    kind: str,
) -> tuple[tuple[float, float], ...]:
    path = resolve_data_path(file_path, base_dir)
    register_provenance(provenance_list, path, kind=kind)

    points: list[tuple[float, float]] = []

    with path.open("r", newline="") as f:
        reader = csv.DictReader(f)

        if reader.fieldnames is None:
            raise ValueError(f"CSV file '{path}' has no header")

        if x_col not in reader.fieldnames:
            raise ValueError(f"CSV file '{path}' is missing column '{x_col}'")

        if y_col not in reader.fieldnames:
            raise ValueError(f"CSV file '{path}' is missing column '{y_col}'")

        for row in reader:
            x = float(row[x_col]) * float(x_scale)
            y = _normalize_sfoc_value(float(row[y_col]), sfoc_unit)
            points.append((x, y))

    if len(points) < 2:
        raise ValueError(f"SFOC CSV '{path}' must contain at least two data rows")

    points.sort(key=lambda p: p[0])
    return tuple(points)


def build_sfoc_model(
    cfg: dict[str, Any] | None,
    base_dir: Path,
    provenance_list: list[dict[str, Any]],
) -> SfocModel:
    if not cfg:
        return ConstantSfoc(200.0)

    t = str(cfg.get("type", "constant")).lower()

    if t == "constant":
        if "value_g_per_kwh" in cfg:
            return ConstantSfoc(float(cfg["value_g_per_kwh"]))

        if "value_kg_per_kwh" in cfg:
            return ConstantSfoc(1000.0 * float(cfg["value_kg_per_kwh"]))

        if "value" in cfg:
            return ConstantSfoc(
                _normalize_sfoc_value(
                    float(cfg["value"]),
                    str(cfg.get("unit", "g/kWh")),
                )
            )

        return ConstantSfoc(200.0)

    if t in ("points", "pwl", "pwl_load_pu"):
        raw_points = cfg.get("points", [])
        sfoc_unit = str(cfg.get("unit", "g/kWh"))

        points = tuple(
            sorted(
                (
                    (float(p[0]), _normalize_sfoc_value(float(p[1]), sfoc_unit))
                    for p in raw_points
                ),
                key=lambda p: p[0],
            )
        )

        if len(points) < 2:
            raise ValueError("SFOC points model requires at least two [load_pu, sfoc] points")

        return LoadPuCsvSfoc(
            points=points,
            extrapolate_below_min=bool(cfg.get("extrapolate_below_min", False)),
            extrapolate_above_max=bool(cfg.get("extrapolate_above_max", False)),
        )

    if t in ("csv", "csv_load_pu", "load_pu_csv"):
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("csv_load_pu SFOC model requires 'file'")

        return LoadPuCsvSfoc(
            points=_load_csv_points(
                file_path=str(file_path),
                base_dir=base_dir,
                provenance_list=provenance_list,
                x_col=str(cfg.get("load_col", "load_pu")),
                y_col=str(cfg.get("sfoc_col", "sfoc_g_per_kwh")),
                x_scale=float(cfg.get("load_scale", 1.0)),
                sfoc_unit=str(cfg.get("unit", "g/kWh")),
                kind="sfoc_csv_load_pu",
            ),
            extrapolate_below_min=bool(cfg.get("extrapolate_below_min", False)),
            extrapolate_above_max=bool(cfg.get("extrapolate_above_max", False)),
        )

    if t in ("csv_power", "power_csv", "power_kw_csv"):
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("power_csv SFOC model requires 'file'")

        return PowerCsvSfoc(
            points_kw=_load_csv_points(
                file_path=str(file_path),
                base_dir=base_dir,
                provenance_list=provenance_list,
                x_col=str(cfg.get("power_col", "power_kw")),
                y_col=str(cfg.get("sfoc_col", "sfoc_g_per_kwh")),
                x_scale=float(cfg.get("power_scale_to_kw", 1.0)),
                sfoc_unit=str(cfg.get("unit", "g/kWh")),
                kind="sfoc_csv_power_kw",
            ),
            extrapolate_below_min=bool(cfg.get("extrapolate_below_min", False)),
            extrapolate_above_max=bool(cfg.get("extrapolate_above_max", False)),
        )

    raise ValueError(f"Unsupported SFOC model type '{t}'")


class ACGeneratorSet(Unit):
    """
    Averaged AC diesel-genset / synchronous-generator power-port model.

    Current simulator alignment:
      - active power is injected into the AC bus
      - reactive power is bookkeeping for apparent power, stator loss, and current limits
      - frequency and voltage droop are logged as functional metrics
      - no Thevenin/switchboard solver, breaker synchronization, or AVR dynamics yet

    Sign convention:
      - positive p_out means electrical power delivered to the bus
    """

    def initialize(self, ctx: SimulationContext) -> None:
        self.p_prev_pu = float(self.params.get("p_init_pu", 0.0))
        self.q_prev_pu = float(self.params.get("q_init_pu", self.params.get("q_ref_pu", 0.0)))

        self.fuel_kg = float(self.params.get("fuel_init_kg", 0.0))
        self.co2_kg = float(self.params.get("co2_init_kg", 0.0))
        self.energy_out_kwh = float(self.params.get("energy_out_init_kwh", 0.0))
        self.energy_internal_kwh = float(self.params.get("energy_internal_init_kwh", 0.0))

        self._sfoc = build_sfoc_model(
            self.params.get("sfoc", None),
            base_dir=ctx.base_dir,
            provenance_list=ctx.provenance,
        )

    # ----------------------------
    # Helpers
    # ----------------------------

    def _port_voltage_pu(self, ctx: SimulationContext) -> float:
        bus = ctx.buses[self.bus]
        return max(1.0e-9, float(getattr(bus, "v_pu", 1.0)))

    def _port_voltage_v(self, ctx: SimulationContext) -> float:
        bus = ctx.buses[self.bus]
        v_base_v = float(getattr(bus.base, "v_base_v", getattr(bus, "nominal_v", 1.0)))
        return max(1.0e-9, self._port_voltage_pu(ctx) * v_base_v)

    def _s_rating_va(self, ctx: SimulationContext) -> float:
        return float(self.params.get("s_rating_va", ctx.buses[self.bus].base.s_base_va))

    def _p_limits_pu(self) -> tuple[float, float]:
        return (
            max(0.0, float(self.params.get("p_min_pu", 0.0))),
            max(0.0, float(self.params.get("p_max_pu", 1.0))),
        )

    def _q_limits_pu(self) -> tuple[float, float]:
        return (
            float(self.params.get("q_min_pu", -1.0e9)),
            float(self.params.get("q_max_pu", +1.0e9)),
        )

    def _current_a(self, p_w: float, q_var: float, v_ll_v: float) -> float:
        s_va = math.sqrt(max(0.0, p_w * p_w + q_var * q_var))
        return s_va / max(math.sqrt(3.0) * v_ll_v, 1.0e-9)

    def _q_ref_pu(self) -> float:
        return float(self.params.get("q_ref_pu", 0.0))

    def _power_caps_w(self, ctx: SimulationContext, q_pu: float | None = None) -> dict[str, float]:
        base = ctx.buses[self.bus].base
        s_rating_va = self._s_rating_va(ctx)
        _, p_max_pu = self._p_limits_pu()

        p_static_cap_w = max(0.0, base.p_from_pu(p_max_pu))

        q_use_pu = self._q_ref_pu() if q_pu is None else float(q_pu)
        q_var = base.p_from_pu(abs(q_use_pu))

        # Apparent-power cap from generator rating.
        p_cap_srating_w = math.sqrt(max(0.0, s_rating_va * s_rating_va - q_var * q_var))

        # Optional terminal current cap.
        v_ll_v = self._port_voltage_v(ctx)
        i_ac_max_a = float(self.params.get("i_ac_max_a", 1.0e12))
        s_current_cap_va = math.sqrt(3.0) * v_ll_v * i_ac_max_a
        p_cap_current_w = math.sqrt(max(0.0, s_current_cap_va * s_current_cap_va - q_var * q_var))

        p_cap_total_w = min(p_static_cap_w, p_cap_srating_w, p_cap_current_w)

        return {
            "p_static_cap_w": p_static_cap_w,
            "p_cap_srating_w": p_cap_srating_w,
            "p_cap_current_w": p_cap_current_w,
            "p_cap_total_w": p_cap_total_w,
        }

    def available_output_power_pu(self, ctx: SimulationContext, q_pu: float | None = None) -> float:
        base = ctx.buses[self.bus].base
        caps = self._power_caps_w(ctx, q_pu=q_pu)
        return max(0.0, base.p_to_pu(caps["p_cap_total_w"]))

    def _stator_loss_w(self, ctx: SimulationContext, p_out_w: float, q_var: float) -> float:
        """
        Stator copper loss using:

            p_scl_pu = r_s * (p^2 + q^2) / v_ll^2

        on generator rating base.
        """
        s_rating_va = self._s_rating_va(ctx)
        rs_pu = float(self.params.get("rs_pu", self.params.get("r_stator_pu", 0.0)))
        v_pu = self._port_voltage_pu(ctx)

        p_tr_pu = p_out_w / max(s_rating_va, 1.0e-9)
        q_tr_pu = q_var / max(s_rating_va, 1.0e-9)

        p_scl_pu = rs_pu * (p_tr_pu * p_tr_pu + q_tr_pu * q_tr_pu) / max(v_pu * v_pu, 1.0e-9)
        return max(0.0, p_scl_pu * s_rating_va)

    # ----------------------------
    # Main step
    # ----------------------------

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        base = ctx.buses[self.bus].base

        mode = str(self.params.get("mode", "run")).lower()
        connected = bool(self.params.get("connected", True))
        running = bool(self.params.get("running", True))

        p_min_pu, p_max_pu = self._p_limits_pu()
        q_min_pu, q_max_pu = self._q_limits_pu()

        if mode in ("off", "standby", "idle") or not running or not connected:
            p_req_pu = 0.0
            q_req_pu = 0.0
        else:
            p_req_pu = float(ctx.setpoints_pu.get(self.name, self.params.get("p_ref_pu", 0.0)))
            p_req_pu = _clamp(p_req_pu, 0.0, p_max_pu)

            # Optional minimum stable load.
            # Disabled at zero request unless enforce_p_min_when_running = true.
            enforce_min = bool(self.params.get("enforce_p_min_when_running", False))
            if p_req_pu > 0.0 or enforce_min:
                p_req_pu = max(p_req_pu, p_min_pu)

            q_req_pu = _clamp(self._q_ref_pu(), q_min_pu, q_max_pu)

        # Ramps.
        rho_p = float(self.params.get("ramp_p_pu_per_s", 1.0e12))
        rho_q = float(self.params.get("ramp_q_pu_per_s", 1.0e12))

        dp_allow = max(0.0, rho_p) * dt_s
        dq_allow = max(0.0, rho_q) * dt_s

        p_cmd_pu = self.p_prev_pu + _clamp(p_req_pu - self.p_prev_pu, -dp_allow, +dp_allow)
        q_cmd_pu = self.q_prev_pu + _clamp(q_req_pu - self.q_prev_pu, -dq_allow, +dq_allow)
        q_cmd_pu = _clamp(q_cmd_pu, q_min_pu, q_max_pu)

        # Static/apparent/current caps.
        caps = self._power_caps_w(ctx, q_pu=q_cmd_pu)
        p_cap_pu = max(0.0, base.p_to_pu(caps["p_cap_total_w"]))
        p_out_pu = _clamp(p_cmd_pu, 0.0, min(p_max_pu, p_cap_pu))

        self.p_prev_pu = p_out_pu
        self.q_prev_pu = q_cmd_pu

        # Electrical terminal values.
        p_out_w = base.p_from_pu(p_out_pu)
        q_var = base.p_from_pu(q_cmd_pu)

        s_va = math.sqrt(max(0.0, p_out_w * p_out_w + q_var * q_var))
        pf = p_out_w / max(s_va, 1.0e-9) if s_va > 1.0e-12 else 1.0

        v_ll_v = self._port_voltage_v(ctx)
        v_ll_pu = self._port_voltage_pu(ctx)
        i_ac_a = self._current_a(p_w=p_out_w, q_var=q_var, v_ll_v=v_ll_v)

        s_rating_va = self._s_rating_va(ctx)
        load_pu_on_rating = p_out_w / max(s_rating_va, 1.0e-9)
        apparent_load_pu_on_rating = s_va / max(s_rating_va, 1.0e-9)

        # Generator electrical loss and internal generated power.
        p_stator_loss_w = self._stator_loss_w(ctx, p_out_w=p_out_w, q_var=q_var)
        p_fixed_loss_w = max(0.0, float(self.params.get("p_fixed_loss_w", 0.0))) if p_out_w > 0.0 else 0.0

        p_loss_w = p_stator_loss_w + p_fixed_loss_w
        p_internal_w = p_out_w + p_loss_w

        eta_electrical = p_out_w / max(p_internal_w, 1.0e-9) if p_out_w > 1.0e-12 else 1.0

        # Fuel consumption.
        # Default basis follows common genset terminal-output SFOC curves.
        fuel_basis = str(self.params.get("fuel_power_basis", "p_out")).lower()

        if fuel_basis in ("p_internal", "internal", "mechanical"):
            p_fuel_basis_w = p_internal_w
        else:
            p_fuel_basis_w = p_out_w

        p_fuel_basis_kw = p_fuel_basis_w / 1000.0
        load_for_sfoc = p_fuel_basis_w / max(s_rating_va, 1.0e-9)

        sfoc_g_per_kwh = self._sfoc.sfoc_g_per_kwh(
            load_pu=load_for_sfoc,
            power_kw=p_fuel_basis_kw,
        )

        fuel_flow_kg_s = (sfoc_g_per_kwh * p_fuel_basis_kw) / (1000.0 * 3600.0)
        fuel_flow_kg_h = fuel_flow_kg_s * 3600.0

        co2_kg_per_kg_fuel = float(self.params.get("co2_kg_per_kg_fuel", 0.0))
        co2_flow_kg_s = fuel_flow_kg_s * co2_kg_per_kg_fuel
        co2_flow_kg_h = co2_flow_kg_s * 3600.0

        self.fuel_kg += fuel_flow_kg_s * dt_s
        self.co2_kg += co2_flow_kg_s * dt_s
        self.energy_out_kwh += (p_out_w / 1000.0) * dt_s / 3600.0
        self.energy_internal_kwh += (p_internal_w / 1000.0) * dt_s / 3600.0

        # Functional frequency and voltage droop metrics only.
        f_ref_hz = float(self.params.get("f_ref_hz", 50.0))
        f_no_load_hz = float(self.params.get("f_no_load_hz", f_ref_hz))

        speed_droop_percent = float(self.params.get("speed_droop_percent", 0.0))
        p_rated_for_droop_w = float(self.params.get("p_rated_for_droop_w", s_rating_va))
        p_droop_pu = p_out_w / max(p_rated_for_droop_w, 1.0e-9)

        f_cmd_hz = f_no_load_hz - (speed_droop_percent / 100.0) * p_droop_pu * f_ref_hz
        omega_cmd_rad_per_s = 2.0 * math.pi * f_cmd_hz

        v_ref_pu = float(self.params.get("v_ref_pu", 1.0))
        voltage_droop_percent = float(self.params.get("voltage_droop_percent", 0.0))
        q_rated_for_droop_var = float(self.params.get("q_rated_for_droop_var", s_rating_va))
        q_droop_pu = q_var / max(q_rated_for_droop_var, 1.0e-9)

        v_cmd_pu = v_ref_pu - (voltage_droop_percent / 100.0) * q_droop_pu
        v_cmd_v = v_cmd_pu * float(base.v_base_v)

        # Flags.
        i_tol_a = float(self.params.get("i_limit_hit_tol_a", 0.5))
        i_ac_max_a = float(self.params.get("i_ac_max_a", 1.0e12))

        current_limit_hit = (
            i_ac_max_a < 1.0e11 and
            i_ac_a >= i_ac_max_a - i_tol_a
        )

        s_tol_va = max(1.0, float(self.params.get("s_limit_hit_tol_va", 10.0)))
        srating_limit_hit = s_va >= s_rating_va - s_tol_va

        output_clipped = abs(p_out_pu - p_cmd_pu) > 1.0e-9

        injections = [
            BusInjection(bus=self.bus, p_w=+p_out_w),
        ]

        metrics = {
            "mode_run": 1.0 if mode not in ("off", "standby", "idle") and running else 0.0,
            "connected": 1.0 if connected else 0.0,
            "running": 1.0 if running else 0.0,

            "p_req_pu": p_req_pu,
            "p_cmd_pu": p_cmd_pu,
            "p_out_pu": p_out_pu,
            "p_out_w": p_out_w,

            "q_req_pu": q_req_pu,
            "q_cmd_pu": q_cmd_pu,
            "q_out_pu": q_cmd_pu,
            "q_out_var": q_var,

            "s_va": s_va,
            "s_rating_va": s_rating_va,
            "pf": pf,
            "load_pu_on_rating": load_pu_on_rating,
            "apparent_load_pu_on_rating": apparent_load_pu_on_rating,

            "v_ll_v": v_ll_v,
            "v_ll_pu": v_ll_pu,
            "i_ac_a": i_ac_a,
            "i_ac_max_a": i_ac_max_a,

            "p_stator_loss_w": p_stator_loss_w,
            "p_fixed_loss_w": p_fixed_loss_w,
            "p_loss_w": p_loss_w,
            "p_internal_w": p_internal_w,
            "eta_electrical": eta_electrical,
            "rs_pu": float(self.params.get("rs_pu", self.params.get("r_stator_pu", 0.0))),

            "sfoc_g_per_kwh": sfoc_g_per_kwh,
            "fuel_flow_kg_s": fuel_flow_kg_s,
            "fuel_flow_kg_h": fuel_flow_kg_h,
            "fuel_kg": self.fuel_kg,

            "co2_flow_kg_s": co2_flow_kg_s,
            "co2_flow_kg_h": co2_flow_kg_h,
            "co2_kg": self.co2_kg,

            "energy_out_kwh": self.energy_out_kwh,
            "energy_internal_kwh": self.energy_internal_kwh,

            "f_cmd_hz": f_cmd_hz,
            "omega_cmd_rad_per_s": omega_cmd_rad_per_s,
            "speed_droop_percent": speed_droop_percent,

            "v_cmd_pu": v_cmd_pu,
            "v_cmd_v": v_cmd_v,
            "voltage_droop_percent": voltage_droop_percent,

            "p_static_cap_w": caps["p_static_cap_w"],
            "p_cap_srating_w": caps["p_cap_srating_w"],
            "p_cap_current_w": caps["p_cap_current_w"],
            "p_cap_total_w": caps["p_cap_total_w"],
            "p_cap_pu": p_cap_pu,

            "current_limit_hit": 1.0 if current_limit_hit else 0.0,
            "srating_limit_hit": 1.0 if srating_limit_hit else 0.0,
            "output_clipped": 1.0 if output_clipped else 0.0,

            "ramp_p_limit_hit": 1.0 if abs(p_req_pu - p_cmd_pu) > 1.0e-12 else 0.0,
            "ramp_q_limit_hit": 1.0 if abs(q_req_pu - q_cmd_pu) > 1.0e-12 else 0.0,
        }

        return StepResult(injections=injections, metrics=metrics)