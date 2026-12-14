"""Segmented mission generator (WP6 commit b; Najjaran and Skjetne 2025, eqs. 1 and 2)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from helpers import REPO_ROOT
from pydantic import ValidationError

from mcpowersimpy.loads.mission import (
    F_DEFAULT,
    KNOT_M_S,
    MissionSpec,
    load_mission_spec,
    mission_trace,
    resolve_segments,
)

EXAMPLE = REPO_ROOT / "src/mcpowersimpy/share/templates/load_profile.mission.yaml"
P_MAX = 1.0e6
US_KN = 10.0


def _spec(segments: list[dict], **kw) -> MissionSpec:
    doc = {"name": "t", "p_e_max_w": P_MAX, "service_speed": US_KN, "segments": segments}
    doc.update(kw)
    return MissionSpec.model_validate(doc)


def _p(u_kn: float, f: float = F_DEFAULT) -> float:
    return f * P_MAX * (u_kn / US_KN) ** 3


def test_f_default_and_knot() -> None:
    assert F_DEFAULT == 0.83
    assert KNOT_M_S == 1852.0 / 3600.0
    assert _spec([{"speed": 5, "duration_s": 1}]).f == 0.83


@pytest.mark.parametrize("u", [0.0, 4.0, 10.0, 12.5])
def test_constant_speed_power_by_hand(u: float) -> None:
    mt = mission_trace(_spec([{"speed": u, "duration_s": 10}]))
    p = mt.columns["p_shaft_w"]
    assert len(p) == 11  # 10 samples and the end row
    assert p == pytest.approx(np.full(11, _p(u)), rel=1e-14, abs=0.0)
    assert np.all(mt.columns["u_m_s"] == pytest.approx(u * KNOT_M_S, rel=1e-15))


def test_f_and_m_s_units() -> None:
    mt = mission_trace(
        _spec([{"speed": 3.0, "duration_s": 2}], f=0.85, speed_unit="m_s", service_speed=6.0)
    )
    assert mt.columns["p_shaft_w"][0] == pytest.approx(0.85 * P_MAX / 8.0, rel=1e-15)


def test_distance_segments() -> None:
    segs = resolve_segments(
        _spec(
            [
                {"speed": 10.0, "distance_m": 1852.0 * 2},  # 2 nmi at 10 kn: 720 s
                {"ramp_to": 0.0, "distance_m": 100.0},  # T = 2 L / (U0 + U1)
            ]
        )
    )
    assert segs[0].duration_s == pytest.approx(720.0, rel=1e-14)
    assert segs[1].duration_s == pytest.approx(200.0 / (10 * KNOT_M_S), rel=1e-14)
    assert segs[1].t_start_s == segs[0].duration_s
    assert segs[0].distance_m == 3704.0


def test_ramp_segment_mean_by_hand() -> None:
    """Mean of f P (U/U_s)^3 over a linear ramp: f P (U1^4 - U0^4) / (4 U_s^3 (U1 - U0))."""
    spec = _spec([{"speed": 4.0, "duration_s": 5}, {"ramp_to": 10.0, "duration_s": 60}])
    s = resolve_segments(spec)[1]
    hand = F_DEFAULT * P_MAX * (10.0**4 - 4.0**4) / (4 * US_KN**3 * (10.0 - 4.0))
    assert s.p_mean_w == pytest.approx(hand, rel=1e-14)
    assert s.energy_j == pytest.approx(hand * 60.0, rel=1e-14)
    assert (s.u0_m_s, s.u1_m_s) == (4.0 * KNOT_M_S, 10.0 * KNOT_M_S)
    # each 1 s sample is the mean over its interval (speeds at the sample bounds)
    mt = mission_trace(spec)
    i = 5 + 7  # 8th sample of the ramp
    ua = (4.0 + 6.0 * 7 / 60) * KNOT_M_S
    ub = (4.0 + 6.0 * 8 / 60) * KNOT_M_S
    k = F_DEFAULT * P_MAX / (US_KN * KNOT_M_S) ** 3
    hand_i = k * (ub**4 - ua**4) / (4 * (ub - ua))
    assert mt.columns["p_shaft_w"][i] == pytest.approx(hand_i, rel=1e-12)


def test_segment_energies_exact() -> None:
    """Sample energies per segment equal E_j (2025, eq. 2), also with a short last sample."""
    spec = _spec(
        [
            {"speed": 0.0, "duration_s": 30},
            {"ramp_to": 11.0, "duration_s": 47.5},
            {"speed": 11.0, "distance_m": 5000.0},
            {"ramp_to": 3.0, "duration_s": 20.25},
            {"ramp_to": 0.0, "duration_s": 0.4},
        ],
        dt_s=2.0,
    )
    mt = mission_trace(spec)
    t = mt.t_s
    dt = np.diff(t)
    p = mt.columns["p_shaft_w"][:-1]
    seg = mt.columns["segment"][:-1]
    assert np.all(dt > 0.0) and np.all(dt <= 2.0 + 1e-12)
    for s in mt.segments:
        m = seg == s.index
        e = math.fsum((p[m] * dt[m]).tolist())
        assert e == pytest.approx(s.energy_j, rel=1e-12, abs=1e-9)
        assert math.fsum(dt[m].tolist()) == pytest.approx(s.duration_s, rel=1e-13)
    assert mt.t_end_s == pytest.approx(math.fsum(s.duration_s for s in mt.segments), rel=1e-15)
    assert t[-1] == mt.t_end_s
    assert mt.columns["p_shaft_w"][-1] == 0.0  # end row: power at the final speed


def test_segment_mean_mode() -> None:
    spec = _spec(
        [{"speed": 5.0, "duration_s": 100}, {"ramp_to": 9.0, "duration_s": 40}],
        segment_mean=True,
    )
    mt = mission_trace(spec)
    assert list(mt.t_s) == [0.0, 100.0, 140.0]
    p = mt.columns["p_shaft_w"]
    assert p[0] == pytest.approx(_p(5.0), rel=1e-14)
    assert p[1] == pytest.approx(mt.segments[1].energy_j / 40.0, rel=1e-14)
    assert p[2] == pytest.approx(_p(9.0), rel=1e-14)


def test_propulsor_shares() -> None:
    spec = _spec(
        [{"ramp_to": 8.0, "duration_s": 30}],
        propulsors=[{"name": "ps", "share": 0.3}, {"name": "sb", "share": 0.7}],
    )
    c = mission_trace(spec).columns
    assert set(c) == {"p_shaft_w", "p_shaft_w_ps", "p_shaft_w_sb", "u_m_s", "segment"}
    assert c["p_shaft_w_ps"] + c["p_shaft_w_sb"] == pytest.approx(c["p_shaft_w"], rel=1e-15)
    assert np.all(c["p_shaft_w_ps"] >= 0.0)


def test_example_spec() -> None:
    spec = load_mission_spec(EXAMPLE)
    segs = resolve_segments(spec)
    assert segs[2].duration_s == pytest.approx(1500.0, rel=1e-14)  # 5 nmi at 12 kn
    assert segs[2].p_mean_w == pytest.approx(0.83 * 1.2e6, rel=1e-14)
    assert math.fsum(s.energy_j for s in segs) / 3.6e6 == pytest.approx(464.540625, rel=1e-13)


@pytest.mark.parametrize(
    ("segments", "kw", "msg"),
    [
        ([{"speed": 0.0, "distance_m": 10}], {}, "non-zero speed"),
        ([{"speed": -1.0, "duration_s": 10}], {}, "greater than or equal"),
        ([{"speed": 1.0, "ramp_to": 2.0, "duration_s": 10}], {}, "exactly one of 'speed'"),
        ([{"speed": 1.0}], {}, "exactly one of 'duration_s'"),
        ([{"speed": 1.0, "duration_s": 0}], {}, "greater than 0"),
        ([], {}, "at least 1"),
        (
            [{"speed": 1.0, "duration_s": 1}],
            {"propulsors": [{"name": "a", "share": 0.5}, {"name": "b", "share": 0.4}]},
            "sum to 1",
        ),
        (
            [{"speed": 1.0, "duration_s": 1}],
            {"propulsors": [{"name": "a", "share": 0.5}, {"name": "a", "share": 0.5}]},
            "unique",
        ),
        ([{"speed": 1.0, "duration_s": 1}], {"f": 1.2}, "less than or equal"),
        ([{"speed": 1.0, "duration_s": 1}], {"speed_kn": 1.0}, "Extra inputs"),
        ([{"speed": 1.0, "duration_s": 1}], {"p_e_max_w": float("inf")}, "finite"),
    ],
)
def test_invalid_specs(segments: list[dict], kw: dict, msg: str) -> None:
    with pytest.raises((ValidationError, ValueError), match=msg):
        resolve_segments(_spec(segments, **kw))
