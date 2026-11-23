"""Columnar time series and log profiles (io.timeseries)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from mcpowersimpy.io.timeseries import TimeSeries, channel_tier, select_channels

UNIT_KPI = {"g": frozenset({"fuel_flow_kg_s"})}


@pytest.mark.parametrize(
    ("name", "tier"),
    [
        ("t_s", "kpi"),
        ("unit.g.ac.P_W", "kpi"),
        ("unit.g.P_loss_W", "kpi"),
        ("unit.g.fuel_flow_kg_s", "kpi"),
        ("unit.g.ac.p_pu", "standard"),
        ("unit.g.ac.Q_var", "standard"),
        ("unit.g.P_int_W", "standard"),
        ("unit.g.sfoc_g_per_kwh", "standard"),
        ("unit.g.flag_limiting", "standard"),
        ("unit.other.fuel_flow_kg_s", "standard"),  # KPI channels are per unit
        ("bus.B.p_residual_pu", "kpi"),
        ("bus.B.unserved_w", "kpi"),
        ("bus.B.v_pu", "standard"),
        ("bus.B.p_residual_w", "full"),
        ("system.unserved_power_w", "kpi"),
        ("solver.converged", "kpi"),
        ("solver.iterations", "full"),
        ("tie.T.p_w", "standard"),
        ("supervisor.battery_soc", "standard"),
    ],
)
def test_channel_tiers(name: str, tier: str) -> None:
    assert channel_tier(name, UNIT_KPI) == tier


def test_profiles_nest_and_patterns_add_channels() -> None:
    names = ["t_s", "unit.g.ac.P_W", "unit.g.ac.p_pu", "bus.B.p_residual_w", "solver.iterations"]
    kpi = select_channels(names, "kpi", unit_kpi=UNIT_KPI)
    std = select_channels(names, "standard", unit_kpi=UNIT_KPI)
    full = select_channels(names, "full", unit_kpi=UNIT_KPI)
    assert kpi == ["t_s", "unit.g.ac.P_W"]
    assert std == ["t_s", "unit.g.ac.P_W", "unit.g.ac.p_pu"]
    assert full == names
    with_bus = select_channels(names, "kpi", ["bus.*"])
    assert with_bus == ["t_s", "unit.g.ac.P_W", "bus.B.p_residual_w"]
    with pytest.raises(ValueError):
        select_channels(names, "verbose")


def test_append_columns_rows_and_late_channels() -> None:
    ts = TimeSeries(["k", "x"], capacity=3, late=lambda n: n.startswith("supervisor."))
    ts.append({"k": 0.0, "x": 1.5, "ignored": 9.0}, {"supervisor.a": 1.0, "other.b": 2.0})
    ts.append({"k": 1.0, "x": 2.5})
    assert len(ts) == 2 and ts.names == ["k", "x", "supervisor.a"]
    np.testing.assert_array_equal(ts.column("x"), [1.5, 2.5])
    a = ts.column("supervisor.a")
    assert a[0] == 1.0 and math.isnan(a[1])  # not returned at row 1
    assert ts[0] == {"k": 0.0, "x": 1.5, "supervisor.a": 1.0}
    assert ts[-1] == {"k": 1.0, "x": 2.5}  # NaN late values are omitted in row dicts
    assert [r["x"] for r in ts] == [1.5, 2.5] and len(ts[0:2]) == 2
    assert "other.b" not in ts and "supervisor.a" in ts
    with pytest.raises(KeyError, match="'x' missing"):
        ts.append({"k": 2.0})
    ts.append({"k": 2.0, "x": 0.0})
    with pytest.raises(IndexError):
        ts.append({"k": 3.0, "x": 0.0})
    assert list(ts.to_frame().columns) == ["k", "x", "supervisor.a"]
    with pytest.raises(ValueError):
        TimeSeries(["a", "a"], 1)
