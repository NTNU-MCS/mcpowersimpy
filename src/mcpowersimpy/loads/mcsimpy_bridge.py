"""Offline bridge to mcsimpy: shaft power trace of a speed mission of R/V Gunnerus (WP6).

D4.2 Sec. 4.7.2 and 6.5 (offline coupling to a hydrodynamic model; App. A name
``mcsimpy_bridge``). mcsimpy (Gezer et al. 2025, GPL-3.0-or-later) is an optional dependency,
imported only when the bridge runs:

    pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3

Vessel: ``GunnerusManeuvering3DoF(dt, method)`` (3-DOF manoeuvring model, zero frequency),
state eta = [N, E, psi], nu = [u, v, r], input tau = [X, Y, N], current U_c flowing toward the
NED direction beta_c. mcsimpy returns motion for given forces; it does not return a demanded
power (D4.2 deviation No. 25). Per integration step k (t_k = k h, values at the step start, tau
held over the step):

    speed PI on X:     e_u = u_ref(t_k) - u,  X_raw = k_p e_u + k_i I,  X = sat(X_raw, X_min, X_max)
                       I <- I + e_u h unless X is saturated and e_u drives it further
                       (conditional integration, anti-windup)
    heading PD on N:   e_psi = wrap(psi_ref - psi) in (-pi, pi],  N = k_p,psi e_psi - k_d,psi r
    relative surge:    u_r = u - U_c cos(beta_c - psi)          (surge relative to the water)
    shaft power:       P_k = X max(u_r, 0) / eta_D               (zero-order hold over the step)

eta_D is the propulsive efficiency (hull, open-water and relative rotative efficiencies; thrust
deduction and wake lumped). Y = 0. The power is split over the propulsors by fixed shares.
Output samples (spacing ``output_dt_s`` = m h) are the means of m step values, so the trace
energy equals the bridge energy sum_k P_k h to rounding (``sample: zoh``). A last row at the end
time holds the power of the controller at the final state. Not modelled: power of the yaw
moment actuators, DP thrust allocation, wave added resistance; the model parameters refer to a
reference velocity of 10 kn. ``docs/modules/mcsimpy_bridge.md``.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import Field, model_validator

from mcpowersimpy.config.schema import Strict
from mcpowersimpy.loads.mission import KNOT_M_S, MissionSegment, Propulsor, speed_at, speed_timeline

MCSIMPY_URL = "https://github.com/NTNU-MCS/mcsimpy.git"
MCSIMPY_COMMIT = "55af1b363c33abe1bcbb6c35bcea39f108d3ce17"
INSTALL_HINT = f"pip install git+{MCSIMPY_URL}@{MCSIMPY_COMMIT[:7]}"

REFERENCES = [
    "mcsimpy, NTNU Marine Cybernetics, GPL-3.0-or-later; Gezer et al. 2025, "
    "doi:10.5281/zenodo.17274093",
    "T. I. Fossen, Handbook of Marine Craft Hydrodynamics and Motion Control, 2nd ed., "
    "Wiley 2021 (relative velocity, propulsive efficiency)",
]


def _default_segments() -> list[MissionSegment]:
    return [
        MissionSegment(label="port", speed=0.0, duration_s=120.0),
        MissionSegment(label="harbour_out", speed=6.0, duration_s=780.0),
        MissionSegment(label="transit", speed=10.0, duration_s=600.0),
        MissionSegment(label="harbour_in", speed=6.0, duration_s=300.0),
        MissionSegment(label="stop", speed=0.0, duration_s=300.0),
    ]


def _default_propulsors() -> list[Propulsor]:
    return [Propulsor(name="ps", share=0.5), Propulsor(name="sb", share=0.5)]


class CurrentSpec(Strict):
    speed_m_s: float = Field(0.5, ge=0.0)
    direction_rad: float = math.pi  # NED direction the current flows toward


class SpeedPI(Strict):
    kp: float = Field(6.0e4, ge=0.0)  # N/(m/s)
    ki: float = Field(2.0e3, ge=0.0)  # N/m
    x_min_n: float = Field(0.0, ge=0.0)
    x_max_n: float = Field(8.0e4, gt=0.0)

    @model_validator(mode="after")
    def _bounds(self) -> SpeedPI:
        if self.x_max_n <= self.x_min_n:
            raise ValueError("speed_pi: x_max_n must exceed x_min_n")
        return self


class HeadingPD(Strict):
    kp: float = Field(4.0e6, ge=0.0)  # N m/rad
    kd: float = Field(4.0e7, ge=0.0)  # N m s/rad


class GunnerusMissionSpec(Strict):
    """Bridge input (module docstring). Defaults: the transit of ``mcsimpy_bridge.md``."""

    name: str = "mcsimpy_gunnerus_transit"
    description: str | None = None
    model: Literal["GunnerusManeuvering3DoF"] = "GunnerusManeuvering3DoF"
    config_file: str = "parV_RVG3DOF.pkl"
    method: Literal["Euler", "RK4"] = "RK4"
    dt_s: float = Field(0.5, gt=0.0)
    output_dt_s: float = Field(1.0, gt=0.0)
    speed_unit: Literal["kn", "m_s"] = "kn"
    initial_speed: float = Field(0.0, ge=0.0)
    segments: list[MissionSegment] = Field(default_factory=_default_segments, min_length=1)
    current: CurrentSpec = Field(default_factory=CurrentSpec)
    psi_ref_rad: float = 0.0
    speed_pi: SpeedPI = Field(default_factory=SpeedPI)
    heading_pd: HeadingPD = Field(default_factory=HeadingPD)
    eta_d: float = Field(0.6, gt=0.0, le=1.0)
    propulsors: list[Propulsor] = Field(default_factory=_default_propulsors)

    @model_validator(mode="after")
    def _check(self) -> GunnerusMissionSpec:
        m = self.output_dt_s / self.dt_s
        if abs(m - round(m)) > 1e-9 * max(1.0, m):
            raise ValueError("output_dt_s must be a whole multiple of dt_s")
        names = [p.name for p in self.propulsors]
        if len(set(names)) != len(names):
            raise ValueError(f"propulsor names must be unique: {names}")
        if self.propulsors and abs(math.fsum(p.share for p in self.propulsors) - 1.0) > 1e-12:
            raise ValueError("propulsor shares must sum to 1")
        total = math.fsum(leg.duration_s for leg in self.legs())
        n = total / self.output_dt_s
        if abs(n - round(n)) > 1e-9 * max(1.0, n):
            raise ValueError(f"mission duration {total} s must be a multiple of output_dt_s")
        return self

    def to_m_s(self, v: float) -> float:
        return v * KNOT_M_S if self.speed_unit == "kn" else v

    def legs(self) -> list[Any]:
        return speed_timeline(self.segments, self.to_m_s, self.initial_speed)


def wrap_pi(a: float) -> float:
    """Angle wrapped to (-pi, pi]."""
    w = math.fmod(a + math.pi, 2.0 * math.pi)
    if w <= 0.0:
        w += 2.0 * math.pi
    return w - math.pi


class Controller:
    """Speed PI on X with conditional integration and heading PD on N (module docstring)."""

    def __init__(self, spec: GunnerusMissionSpec) -> None:
        self.pi = spec.speed_pi
        self.pd = spec.heading_pd
        self.psi_ref = spec.psi_ref_rad
        self.integral = 0.0

    def output(self, u_ref: float, u: float, psi: float, r: float) -> tuple[float, float, float]:
        """(X, N, X_raw) without changing the integrator."""
        e = u_ref - u
        x_raw = self.pi.kp * e + self.pi.ki * self.integral
        x = min(max(x_raw, self.pi.x_min_n), self.pi.x_max_n)
        n = self.pd.kp * wrap_pi(self.psi_ref - psi) - self.pd.kd * r
        return x, n, x_raw

    def step(self, u_ref: float, u: float, psi: float, r: float, h: float) -> tuple[float, float]:
        """(X, N) at the step start; then the integrator update over the step."""
        x, n, x_raw = self.output(u_ref, u, psi, r)
        e = u_ref - u
        winding = (x_raw > self.pi.x_max_n and e > 0.0) or (x_raw < self.pi.x_min_n and e < 0.0)
        if not winding:
            self.integral += e * h
        return x, n


def shaft_power_w(x_n: float, u_r: float, eta_d: float) -> float:
    """P = X max(u_r, 0) / eta_D."""
    return x_n * max(u_r, 0.0) / eta_d


@dataclass(frozen=True)
class BridgeTrace:
    """Output arrays, column info, end time, bridge energy and provenance of a bridge run."""

    t_s: np.ndarray
    columns: dict[str, np.ndarray]
    info: dict[str, dict[str, str]]
    t_end_s: float
    energy_j: float
    source: dict[str, Any]


def _require_mcsimpy() -> Any:
    try:
        from mcsimpy.simulator import gunnerus
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(f"mcsimpy is not installed; install it with: {INSTALL_HINT}") from exc
    return gunnerus


def mcsimpy_provenance(config_file: str) -> dict[str, Any]:
    """Installed mcsimpy version and commit, and the vessel parameter file with its SHA-256."""
    gunnerus = _require_mcsimpy()
    info: dict[str, Any] = {"url": MCSIMPY_URL, "version": metadata.version("mcsimpy")}
    commit = None
    try:
        direct = json.loads(metadata.distribution("mcsimpy").read_text("direct_url.json") or "{}")
        commit = direct.get("vcs_info", {}).get("commit_id")
    except (FileNotFoundError, json.JSONDecodeError):  # pragma: no cover
        pass
    info["commit"] = commit
    cfg = Path(gunnerus.GUNNERUS_DATA) / config_file
    info["config_file"] = f"vessel_data/gunnerus/{config_file}"
    info["config_sha256"] = hashlib.sha256(cfg.read_bytes()).hexdigest()
    return info


def run_gunnerus_mission(
    spec: GunnerusMissionSpec, vessel_factory: Callable[[float, str], Any] | None = None
) -> BridgeTrace:
    """Run the mission and return the output trace (module docstring).

    ``vessel_factory(dt, method)`` replaces the mcsimpy vessel (tests); it must provide
    ``integrate(U_c, beta_c, tau)``, ``get_eta()``, ``get_nu()`` and ``set_nu(nu)``.
    """
    if vessel_factory is None:
        gunnerus = _require_mcsimpy()
        vessel = gunnerus.GunnerusManeuvering3DoF(
            spec.dt_s, method=spec.method, config_file=spec.config_file
        )
        mc = mcsimpy_provenance(spec.config_file)
        mc["reference_velocity_m_s"] = float(np.asarray(vessel._ref_vel).ravel()[0])
    else:
        vessel = vessel_factory(spec.dt_s, spec.method)
        mc = {"stub": True}
    h = spec.dt_s
    legs = spec.legs()
    t_end = math.fsum(leg.duration_s for leg in legs)
    n = round(t_end / h)
    m = round(spec.output_dt_s / h)
    u0 = spec.to_m_s(spec.initial_speed)
    if u0 > 0.0:
        vessel.set_nu(np.array([u0, 0.0, 0.0]))
    uc, bc = spec.current.speed_m_s, spec.current.direction_rad
    ctl = Controller(spec)
    names = ("p", "u", "u_ref", "u_r", "psi", "x", "n")
    rec = {k: np.empty(n) for k in names}

    def state() -> tuple[float, float, float]:
        eta = np.array(vessel.get_eta(), dtype=float)
        nu = np.array(vessel.get_nu(), dtype=float)
        return float(nu[0]), float(eta[2]), float(nu[2])

    for k in range(n):
        u, psi, r = state()
        u_ref = speed_at(legs, k * h)
        x, nn = ctl.step(u_ref, u, psi, r, h)
        u_r = u - uc * math.cos(bc - psi)
        for key, v in zip(
            names, (shaft_power_w(x, u_r, spec.eta_d), u, u_ref, u_r, psi, x, nn), strict=True
        ):
            rec[key][k] = v
        vessel.integrate(uc, bc, np.array([x, 0.0, nn]))
    u, psi, r = state()
    u_ref = speed_at(legs, t_end)
    x, nn, _ = ctl.output(u_ref, u, psi, r)
    u_r = u - uc * math.cos(bc - psi)
    end = {
        "p": shaft_power_w(x, u_r, spec.eta_d),
        "u": u,
        "u_ref": u_ref,
        "u_r": u_r,
        "psi": psi,
        "x": x,
        "n": nn,
    }
    n_out = n // m

    def means(a: np.ndarray) -> np.ndarray:
        return np.array([math.fsum(row) / m for row in a.reshape(n_out, m).tolist()])

    t = np.append(np.arange(n_out) * spec.output_dt_s, t_end)
    p = np.append(means(rec["p"]), end["p"])
    columns: dict[str, np.ndarray] = {"p_shaft_w": p}
    info: dict[str, dict[str, str]] = {
        "p_shaft_w": {"quantity": "shaft_power", "unit": "W", "sample": "zoh"}
    }
    for prop in spec.propulsors:
        columns[f"p_shaft_w_{prop.name}"] = prop.share * p
        info[f"p_shaft_w_{prop.name}"] = {"quantity": "shaft_power", "unit": "W", "sample": "zoh"}
    diag = {
        "u_m_s": ("u", "surge_speed", "m/s"),
        "u_ref_m_s": ("u_ref", "surge_speed_reference", "m/s"),
        "u_r_m_s": ("u_r", "surge_speed_relative_to_water", "m/s"),
        "psi_rad": ("psi", "heading", "rad"),
        "x_n": ("x", "surge_force", "N"),
        "n_nm": ("n", "yaw_moment", "N m"),
    }
    for col, (key, qty, unit) in diag.items():
        columns[col] = np.append(means(rec[key]), end[key])
        info[col] = {"quantity": qty, "unit": unit, "sample": "zoh"}
    energy = math.fsum((rec["p"] * h).tolist())
    source = {
        "model": f"mcsimpy {spec.model} (3-DOF manoeuvring, zero frequency) with the "
        "mcpowersimpy bridge controller; P_shaft = X max(u_r, 0) / eta_D",
        "references": REFERENCES,
        "mcsimpy": mc,
        "spec": spec.model_dump(mode="json"),
        "integration_steps": n,
        "bridge_energy_j": energy,
        "environment": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
    }
    return BridgeTrace(t, columns, info, t_end, energy, source)


def load_bridge_spec(path: Path | str) -> GunnerusMissionSpec:
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return GunnerusMissionSpec.model_validate(data)


def write_gunnerus_trace(spec: GunnerusMissionSpec, path: Path | str, **kwargs: Any) -> dict:
    """Run the bridge and write the trace with its sidecar (``trace_format.write_trace``)."""
    from mcpowersimpy.loads.trace_format import write_trace

    bt = run_gunnerus_mission(spec)
    return write_trace(
        path, bt.t_s, bt.columns, bt.info, t_end_s=bt.t_end_s, source=bt.source, **kwargs
    )
