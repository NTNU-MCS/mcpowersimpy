"""Contract suite over every registered v1 unit type: sign, loss closure, limits, channels,
finite outputs and mode rejection (CLAUDE.md unit test rules)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from plant_samples import buses, ctx, make, samples

from mcpowersimpy.core.contract import (
    BALANCING_MODES,
    Category,
    Mode,
    PortFlow,
    PortKind,
    check_port_flows,
)
from mcpowersimpy.core.network import NO_POWER_MODES
from mcpowersimpy.core.registry import default_registry

REG = default_registry()
TYPES = REG.names()


@pytest.fixture(scope="module")
def fc_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("fc")


def drive_port(unit) -> str:
    if unit.reference_port is not None:
        return unit.reference_port
    if unit.balancing_port is not None:
        return unit.balancing_port
    if unit.mode is Mode.PASSIVE:
        return unit.ports[-1].name
    return unit.ports[0].name


def active_modes(type_name: str) -> list[str]:
    return sorted(m.value for m in REG.get(type_name).modes if m not in NO_POWER_MODES)


def cases() -> list:
    out = []
    for t in TYPES:
        for m in active_modes(t):
            if t == "PowerSource" and m == "Vf":
                continue  # sample bus is DC; Vf is covered in test_power_source_mode_by_bus
            out.append(pytest.param(t, m, id=f"{t}-{m}"))
    return out


def test_registry_covers_the_approved_types() -> None:
    assert set(TYPES) == {
        "ConstantPowerLoad",
        "TimeSeriesLoad",
        "PowerSource",
        "DcDcConverter",
        "AFEMvacMvdcConverter",
        "DABMvdcLvdcConverter",
        "LvdcLvacInverter",
        "AcTransformer",
        "ACGeneratorSet",
        "BatteryPack",
        "FuelCell",
        "FuelCellSystem",
        "FcLvdcConv",
        "StochasticHotelLoad",
    }


def test_every_type_has_a_sample(fc_dir: Path) -> None:
    assert set(samples(fc_dir)) == set(TYPES)


@pytest.mark.parametrize(("type_name", "mode"), cases())
def test_sweep_sign_loss_and_finite(type_name: str, mode: str, fc_dir: Path) -> None:
    """Sweep the drive port over its capability: loss >= 0, finite flows, sign of P_int
    (converters 0, producers > 0 when delivering, ideal consumers -P_useful with loss 0)."""
    probe = make(type_name, fc_dir, mode=mode)
    c = ctx()
    port = drive_port(probe)
    cap = probe.capability(c)[port]
    s_base = c.buses[probe.port_buses[port]].base.s_base_va
    lo = cap.p_min_w if math.isfinite(cap.p_min_w) else -0.8 * s_base
    hi = cap.p_max_w if math.isfinite(cap.p_max_w) else 0.8 * s_base
    for p in np.linspace(lo, hi, 9):
        unit = make(type_name, fc_dir, mode=mode)
        flows = unit.transfer(c, port, PortFlow(float(p)))
        assert flows[port].p_w == pytest.approx(float(p), rel=1e-12, abs=1e-9)
        assert check_port_flows(unit, flows, 1e-6, c) == [], (p, flows)
        p_int = unit.internal_power_w(flows, c)
        assert math.isfinite(p_int)
        if unit.category is Category.CONVERTER:
            assert p_int == 0.0
        if unit.category is Category.CONSUMER:  # useful power: P_int = -P_useful, loss 0
            assert p_int == pytest.approx(-sum(f.p_w for f in flows.values()), abs=1e-9)
            assert unit.loss_w(flows, c) == pytest.approx(0.0, abs=1e-9)
        if unit.category is Category.PRODUCER and p < -1.0:
            assert p_int > 0.0
        metrics = unit.commit(c, flows, c.dt_s)
        assert set(metrics) == set(unit.channels())
        assert len(unit.channels()) == len(set(unit.channels()))
        assert all(math.isfinite(v) for v in metrics.values()), metrics
        assert metrics["P_loss_W"] >= -1e-6
        assert metrics["P_loss_W"] == pytest.approx(unit.loss_w(flows, c), abs=1e-6) or (
            unit.category in (Category.STORAGE, Category.PRODUCER)
        )


@pytest.mark.parametrize("type_name", TYPES)
def test_transfer_round_trip_between_ports(type_name: str, fc_dir: Path) -> None:
    unit = make(type_name, fc_dir)
    if len(unit.ports) != 2:
        pytest.skip("single-port unit")
    c = ctx()
    port = drive_port(unit)
    other = next(p.name for p in unit.ports if p.name != port)
    cap = unit.capability(c)[port]
    for p in (
        cap.p_min_w * 0.5 if math.isfinite(cap.p_min_w) else -2e5,
        cap.p_max_w * 0.5 if math.isfinite(cap.p_max_w) else 2e5,
    ):
        if p == 0.0:
            continue
        fwd = unit.transfer(c, port, PortFlow(p))
        back = unit.transfer(c, other, fwd[other])
        assert back[port].p_w == pytest.approx(p, rel=1e-7, abs=1e-6)


@pytest.mark.parametrize("type_name", TYPES)
def test_capability_is_ordered_and_ports_match(type_name: str, fc_dir: Path) -> None:
    unit = make(type_name, fc_dir)
    caps = unit.capability(ctx())
    assert set(caps) == {p.name for p in unit.ports}
    for cap in caps.values():
        assert cap.p_min_w <= cap.p_max_w
        assert not math.isnan(cap.p_min_w) and not math.isnan(cap.p_max_w)


@pytest.mark.parametrize("type_name", TYPES)
def test_unsupported_modes_are_rejected(type_name: str, fc_dir: Path) -> None:
    unit = make(type_name, fc_dir)
    for m in set(Mode) - unit.modes:
        with pytest.raises(ValueError):
            unit.set_mode(m)


@pytest.mark.parametrize("type_name", TYPES)
def test_unknown_params_are_rejected(type_name: str, fc_dir: Path) -> None:
    with pytest.raises(ValueError):
        make(type_name, fc_dir, not_a_parameter=1.0)


@pytest.mark.parametrize("type_name", TYPES)
def test_balancing_units_declare_a_dc_or_ac_regulated_port(type_name: str, fc_dir: Path) -> None:
    unit = make(type_name, fc_dir)
    for m in unit.modes & BALANCING_MODES:
        try:
            unit.set_mode(m)
        except ValueError:  # mode not available on this bus kind (PowerSource)
            continue
        port = unit.regulated_port()
        kind = unit.port_spec(port).kind
        assert (m is Mode.VDC and kind is PortKind.DC) or (
            m in (Mode.VF, Mode.DROOP) and kind is PortKind.AC
        )


@pytest.mark.parametrize("type_name", TYPES)
def test_every_regulated_port_has_a_finite_window(type_name: str, fc_dir: Path) -> None:
    """WP4: each balancing mode and each selectable regulated port (``mode_ports``,
    ``balancing_ports``) gives an ordered window with a finite bound at that port, so the
    balance solver limits the delivery there."""
    probe = make(type_name, fc_dir)
    choices: list[tuple[Mode, str | None]] = []
    for m in probe.modes & BALANCING_MODES:
        choices.append((m, None))
        for port in probe.balancing_ports or ():
            choices.append((m, port))
    for m, port in choices:
        unit = make(type_name, fc_dir)
        try:
            unit.set_mode(m, port)
        except ValueError:  # mode or port not available on this port kind
            continue
        cap = unit.limited_capability(ctx())[unit.regulated_port()]
        assert cap.p_min_w <= cap.p_max_w
        assert math.isfinite(cap.p_min_w) or math.isfinite(cap.p_max_w), (m, port)


def test_bus_following_port_takes_the_bus_kind(fc_dir: Path) -> None:
    b = buses()
    for bus in ("DC1", "AC1"):
        load = REG.get("ConstantPowerLoad").cls(
            "l", {"terminal": bus}, params={"p_w": 1.0}, port_kinds={"terminal": b[bus].kind}
        )
        assert load.port_spec("terminal").kind is b[bus].kind
    with pytest.raises(ValueError, match="needs a kind"):
        REG.get("ConstantPowerLoad").cls("l", {"terminal": "DC1"})
    # The class declaration stays bus-following.
    assert REG.get("ConstantPowerLoad").cls.ports[0].kind is None


@pytest.mark.parametrize("type_name", TYPES)
def test_non_finite_params_are_rejected(type_name: str, fc_dir: Path) -> None:
    model = REG.get(type_name).params_model
    name = next(n for n, f in model.model_fields.items() if f.annotation in (float, float | None))
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError):
            make(type_name, fc_dir, **{name: bad})
