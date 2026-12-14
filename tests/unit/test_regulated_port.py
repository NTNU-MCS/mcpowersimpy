"""Regulated-port choice and grid-forming AFE on the unit contract (WP4 commit b).

Hand calculations with constant efficiencies: for a two-port with eta at the output port
(reference-model convention) the window at the output port [a, b] maps to the opposite port as
[-eta b, -a / eta] (P_other = -eta x for x >= 0, -x / eta for x < 0).
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from plant_samples import buses, ctx, samples

from mcpowersimpy.core.contract import Mode, PortFlow, PortKind
from mcpowersimpy.core.network import Network
from mcpowersimpy.core.registry import default_registry

REG = default_registry()
CONST = {"type": "constant", "eta": 0.98}


def dab(fc_dir: Path, **kw):
    ports, params = samples(fc_dir)["DABMvdcLvdcConverter"]
    params = {**params, "efficiency": CONST}
    return REG.get("DABMvdcLvdcConverter").cls("dab", ports, params=params, **kw)


def afe(fc_dir: Path, **kw):
    ports, params = samples(fc_dir)["AFEMvacMvdcConverter"]
    params = {**params, "efficiency": CONST, "p_min_pu": -1.0, "q_ref_pu": 0.0}
    return REG.get("AFEMvacMvdcConverter").cls("afe", ports, params=params, **kw)


@pytest.fixture
def fc_dir(tmp_path: Path) -> Path:
    return tmp_path


def test_dab_default_regulates_lv(fc_dir: Path) -> None:
    u = dab(fc_dir, mode="Vdc")
    assert u.regulated_port() == "lv" and u.output_port() == "lv"
    assert u.port_override is None


def test_dab_holds_mv_with_the_lv_window_mapped(fc_dir: Path) -> None:
    u = dab(fc_dir, mode="Vdc", regulated_port="mv")
    c = ctx()
    assert u.regulated_port() == "mv"
    assert u.output_port() == "lv"  # supervisors keep the class output port
    assert u.voltage_setpoint().f_ref_pu is None
    raw = u.capability(c)
    assert math.isinf(raw["mv"].p_min_w) and math.isinf(raw["mv"].p_max_w)
    a, b = raw["lv"].p_min_w, raw["lv"].p_max_w
    assert a < 0.0 < b
    mapped = u.limited_capability(c)["mv"]
    assert mapped.p_min_w == pytest.approx(-0.98 * b, rel=1e-12)
    assert mapped.p_max_w == pytest.approx(-a / 0.98, rel=1e-12)
    # The lv window itself is unchanged.
    assert u.limited_capability(c)["lv"].p_min_w == a


def test_port_choice_is_kept_across_mode_changes_and_validated(fc_dir: Path) -> None:
    u = dab(fc_dir, mode="Vdc", regulated_port="mv")
    u.set_mode(Mode.P)
    u.set_mode(Mode.VDC)
    assert u.regulated_port() == "mv"
    u.set_mode(Mode.VDC, "lv")
    assert u.regulated_port() == "lv"
    with pytest.raises(ValueError, match="cannot be selected"):
        u.set_mode(Mode.VDC, "dc")
    with pytest.raises(ValueError, match="cannot be selected"):
        afe(fc_dir, mode="Vdc", regulated_port="ac")  # the AFE has no instance port choice


def test_afe_grid_forming_regulates_ac(fc_dir: Path) -> None:
    for mode in ("Vf", "droop"):
        u = afe(fc_dir, mode=mode)
        assert u.regulated_port() == "ac" and u.output_port() == "dc"
        assert u.voltage_setpoint().f_ref_pu == 1.0
        assert u.flags().gfm_role
    assert afe(fc_dir, mode="Vdc").regulated_port() == "dc"


def test_afe_ac_window_in_vf(fc_dir: Path) -> None:
    """dc window D in [-1, 1] pu (p_min_pu -1, AC current limit 200 A at 3.3 kV = 1.143 MVA
    is not binding): P_dc in [-1, 1] MW maps to P_ac in [-0.98, 1 / 0.98] MW."""
    u = afe(fc_dir, mode="Vf")
    c = ctx()
    dc_cap = u.capability(c)["dc"]
    assert (dc_cap.p_min_w, dc_cap.p_max_w) == pytest.approx((-1.0e6, 1.0e6), rel=1e-12)
    ac_cap = u.limited_capability(c)["ac"]
    assert ac_cap.p_min_w == pytest.approx(-0.98e6, rel=1e-12)
    assert ac_cap.p_max_w == pytest.approx(1.0e6 / 0.98, rel=1e-12)


def test_afe_reactive_power_follows_the_island_when_forming(fc_dir: Path) -> None:
    c = ctx()
    forming = afe(fc_dir, mode="Vf").transfer(c, "ac", PortFlow(-100e3, -30e3))
    assert forming["ac"].q_var == -30e3  # the island share passed by the solver
    out = afe(fc_dir, mode="Vdc").transfer(c, "ac", PortFlow(100e3, -30e3))
    assert out["ac"].q_var == 0.0  # q_ref_pu = 0: set by the converter


def test_mode_kind_mismatch_is_rejected(fc_dir: Path) -> None:
    ports, params = samples(fc_dir)["PowerSource"]
    cls = REG.get("PowerSource").cls
    with pytest.raises(ValueError):
        cls("s", ports, mode="Vf", params=params, port_kinds={"terminal": PortKind.DC})


def test_topology_key_contains_the_port_choice(fc_dir: Path) -> None:
    b = buses()
    u = dab(fc_dir, mode="Vdc")
    net = Network(b.values(), [u])
    k1 = net.state_key()
    u.set_mode(Mode.VDC, "mv")
    assert net.state_key() != k1
