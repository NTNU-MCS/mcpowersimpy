"""Segmented mission generator: shaft power trace from a speed profile (WP6; D4.2 Sec. 4.7.2).

Propulsion power model (Najjaran, Skjetne and Godø 2023, eq. 16; Najjaran and Skjetne 2025,
eq. 1, after Goldsworthy and Goldsworthy 2015):

    P(U) = f P_e,max (U / U_s)^3

with P_e,max the maximum (main-engine, shaft) power, U_s the service speed and f the fraction of
P_e,max used at service speed. f is vessel-specific: 0.83 is the default (Najjaran and Skjetne
2025, after ICF International 2009), 0.85 is used in the 2023 paper, and the typical range is
0.8 to 0.9. Users set it for their vessel.

Route segments (Najjaran and Skjetne 2025, Sec. 2.1): segment j has duration T_j and a speed
that is constant (``speed``) or changes linearly from the end speed of the previous segment to
``ramp_to``. A distance L_j gives T_j = L_j / U (constant) or T_j = 2 L_j / (U_0 + U_1) (ramp).
Port stays are segments at speed 0 with a duration.

Samples (sample time h = ``dt_s``, restarted at each segment start; the last sample of a segment
is shorter when T_j is not a multiple of h). Each sample is the exact mean of P over its
interval [tau_a, tau_b]; with U linear in time,

    mean P = f P_e,max (U_a + U_b)(U_a^2 + U_b^2) / (4 U_s^3),

so the samples are zero-order-hold values whose energy equals the segment energy

    E_j = f P_e,max T_j (U_0 + U_1)(U_0^2 + U_1^2) / (4 U_s^3)            (2025, eq. 2)

to rounding. ``segment_mean: true`` writes one sample per segment, the average power
P_bar_j = E_j / T_j (2025, eq. 2). A last row at the end time T = sum T_j holds the power at the
final speed (the trace span is [0, T]). Propulsor columns are P times their shares.
``docs/modules/mission_generator.md``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import Field, model_validator

from mcpowersimpy.config.schema import Strict

KNOT_M_S = 1852.0 / 3600.0
F_DEFAULT = 0.83

REFERENCES = [
    "S. Najjaran, R. Skjetne, Ocean Engineering 322 (2025) 120223, eqs. 1 and 2, Sec. 2.1",
    "S. Najjaran, R. Skjetne, J. M. K. Godø, OMAE2023-104731, eq. 16",
]


class MissionSegment(Strict):
    """One route segment: ``speed`` or ``ramp_to``, and ``duration_s`` or ``distance_m``."""

    speed: float | None = Field(None, ge=0.0)
    ramp_to: float | None = Field(None, ge=0.0)
    duration_s: float | None = Field(None, gt=0.0)
    distance_m: float | None = Field(None, gt=0.0)
    label: str | None = None

    @model_validator(mode="after")
    def _one_of(self) -> MissionSegment:
        if (self.speed is None) == (self.ramp_to is None):
            raise ValueError("a segment sets exactly one of 'speed' and 'ramp_to'")
        if (self.duration_s is None) == (self.distance_m is None):
            raise ValueError("a segment sets exactly one of 'duration_s' and 'distance_m'")
        return self


class Propulsor(Strict):
    name: str = Field(pattern=r"^[A-Za-z0-9_]+$")
    share: float = Field(gt=0.0, le=1.0)


class MissionSpec(Strict):
    """Segmented mission (module docstring). Speeds in ``speed_unit``; powers in W."""

    name: str
    description: str | None = None
    speed_unit: Literal["kn", "m_s"] = "kn"
    p_e_max_w: float = Field(gt=0.0)
    service_speed: float = Field(gt=0.0)
    f: float = Field(F_DEFAULT, gt=0.0, le=1.0)
    initial_speed: float = Field(0.0, ge=0.0)
    dt_s: float = Field(1.0, gt=0.0)
    segment_mean: bool = False
    propulsors: list[Propulsor] = Field(default_factory=list)
    segments: list[MissionSegment] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> MissionSpec:
        names = [p.name for p in self.propulsors]
        if len(set(names)) != len(names):
            raise ValueError(f"propulsor names must be unique: {names}")
        if self.propulsors:
            total = math.fsum(p.share for p in self.propulsors)
            if abs(total - 1.0) > 1e-12:
                raise ValueError(f"propulsor shares must sum to 1 (got {total!r})")
        return self

    def to_m_s(self, v: float) -> float:
        return v * KNOT_M_S if self.speed_unit == "kn" else v


@dataclass(frozen=True)
class SegmentResult:
    """Resolved segment: start time, duration, speeds (m/s), distance, energy, mean power."""

    index: int
    label: str | None
    t_start_s: float
    duration_s: float
    u0_m_s: float
    u1_m_s: float
    distance_m: float
    energy_j: float
    p_mean_w: float


@dataclass(frozen=True)
class MissionTrace:
    """Trace arrays, column info and the resolved segments of a mission."""

    t_s: np.ndarray
    columns: dict[str, np.ndarray]
    info: dict[str, dict[str, str]]
    t_end_s: float
    segments: list[SegmentResult]
    spec: MissionSpec

    def source(self) -> dict[str, Any]:
        """Sidecar ``source``: model, references, the full spec and the resolved segments."""
        return {
            "model": "segmented mission, P = f P_e,max (U / U_s)^3",
            "references": REFERENCES,
            "spec": self.spec.model_dump(mode="json"),
            "segments": [asdict(s) for s in self.segments],
        }


def _p_mean(k: float, ua: float, ub: float) -> float:
    """Mean of k U^3 over an interval on which U changes linearly from ua to ub."""
    return k * (ua + ub) * (ua * ua + ub * ub) / 4.0


@dataclass(frozen=True)
class SpeedLeg:
    """Resolved segment of a speed profile: start, duration, speeds (m/s), distance."""

    index: int
    label: str | None
    t_start_s: float
    duration_s: float
    u0_m_s: float
    u1_m_s: float
    distance_m: float


def speed_timeline(
    segments: list[MissionSegment], to_m_s: Any, initial_speed: float
) -> list[SpeedLeg]:
    """Start times, durations and speeds of the segments (``to_m_s`` converts spec speeds)."""
    out: list[SpeedLeg] = []
    u_prev = to_m_s(initial_speed)
    durations: list[float] = []
    for j, seg in enumerate(segments):
        if seg.speed is not None:
            u0 = u1 = to_m_s(seg.speed)
        else:
            u0, u1 = u_prev, to_m_s(seg.ramp_to)
        if seg.duration_s is not None:
            dur = float(seg.duration_s)
            dist = dur * (u0 + u1) / 2.0
        else:
            if u0 + u1 <= 0.0:
                raise ValueError(f"segment {j}: a distance needs a non-zero speed")
            dist = float(seg.distance_m)  # type: ignore[arg-type]
            dur = 2.0 * dist / (u0 + u1)
        out.append(SpeedLeg(j, seg.label, math.fsum(durations), dur, u0, u1, dist))
        durations.append(dur)
        u_prev = u1
    return out


def speed_at(legs: list[SpeedLeg], t: float) -> float:
    """Speed (m/s) of the profile at time t: linear within a leg, the end speed after the last."""
    for leg in legs:
        if t < leg.t_start_s + leg.duration_s:
            tau = max(0.0, t - leg.t_start_s)
            return leg.u0_m_s + (leg.u1_m_s - leg.u0_m_s) * (tau / leg.duration_s)
    return legs[-1].u1_m_s


def resolve_segments(spec: MissionSpec) -> list[SegmentResult]:
    """Durations, speeds and energies of the segments."""
    u_s = spec.to_m_s(spec.service_speed)
    k = spec.f * spec.p_e_max_w / u_s**3
    out: list[SegmentResult] = []
    for leg in speed_timeline(spec.segments, spec.to_m_s, spec.initial_speed):
        p_bar = _p_mean(k, leg.u0_m_s, leg.u1_m_s)
        out.append(
            SegmentResult(
                leg.index,
                leg.label,
                leg.t_start_s,
                leg.duration_s,
                leg.u0_m_s,
                leg.u1_m_s,
                leg.distance_m,
                p_bar * leg.duration_s,
                p_bar,
            )
        )
    return out


def mission_trace(spec: MissionSpec) -> MissionTrace:
    """Shaft power trace of a mission (module docstring)."""
    u_s = spec.to_m_s(spec.service_speed)
    k = spec.f * spec.p_e_max_w / u_s**3
    segs = resolve_segments(spec)
    h = spec.dt_s
    t: list[float] = []
    p: list[float] = []
    u: list[float] = []
    idx: list[float] = []
    for s in segs:
        if spec.segment_mean:
            taus = [0.0, s.duration_s]
        else:
            n = max(1, math.ceil(s.duration_s / h - 1e-9))
            taus = [i * h for i in range(n)] + [s.duration_s]
        du = s.u1_m_s - s.u0_m_s
        speeds = [s.u0_m_s + du * (tau / s.duration_s) for tau in taus[:-1]] + [s.u1_m_s]
        for i in range(len(taus) - 1):
            ua, ub = speeds[i], speeds[i + 1]
            t.append(s.t_start_s + taus[i])
            p.append(_p_mean(k, ua, ub))
            u.append(0.5 * (ua + ub))
            idx.append(float(s.index))
    t_end = math.fsum(s.duration_s for s in segs)
    u_end = segs[-1].u1_m_s
    t.append(t_end)
    p.append(k * u_end**3)
    u.append(u_end)
    idx.append(float(segs[-1].index))
    p_arr = np.array(p)
    columns: dict[str, np.ndarray] = {"p_shaft_w": p_arr}
    info: dict[str, dict[str, str]] = {
        "p_shaft_w": {"quantity": "shaft_power", "unit": "W", "sample": "zoh"}
    }
    for prop in spec.propulsors:
        name = f"p_shaft_w_{prop.name}"
        columns[name] = prop.share * p_arr
        info[name] = {"quantity": "shaft_power", "unit": "W", "sample": "zoh"}
    columns["u_m_s"] = np.array(u)
    info["u_m_s"] = {"quantity": "speed", "unit": "m/s", "sample": "zoh"}
    columns["segment"] = np.array(idx)
    info["segment"] = {"quantity": "segment_index", "unit": "1", "sample": "zoh"}
    return MissionTrace(np.array(t), columns, info, t_end, segs, spec)


def load_mission_spec(path: Path | str) -> MissionSpec:
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return MissionSpec.model_validate(data)


def write_mission(spec: MissionSpec, path: Path | str, **kwargs: Any) -> dict[str, Any]:
    """Generate the mission trace and write it with its sidecar (``trace_format.write_trace``)."""
    from mcpowersimpy.loads.trace_format import write_trace

    mt = mission_trace(spec)
    return write_trace(
        path, mt.t_s, mt.columns, mt.info, t_end_s=mt.t_end_s, source=mt.source(), **kwargs
    )
