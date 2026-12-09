"""GensetPeakShaving (WP8): rules against hand calculations on a fake EEMS I/O.

One genset ``g`` (rating 1 MW on GEN), one BESS converter ``c`` (ESS -> LV, output rating 1 MW,
LV S_base 1 MVA) with battery ``b`` on ESS. Defaults of the tests: shaving start 0.85, target 0.80,
gain 0.8; recharge below 0.60 to 0.65, soc_target 0.60, p_max_pu 0.2, k_soc 10; SoC window
min_support 0.30, max_charge 0.78; eta_assumed 0.9.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import ValidationError

from mcpowersimpy.control.eems.api import (
    BusBase,
    BusObs,
    KpiObs,
    Observation,
    PmsObs,
    PortObs,
    UnitObs,
)
from mcpowersimpy.control.eems.io import Roles
from mcpowersimpy.control.eems.strategies.peak_shaving import (
    GensetPeakShaving,
    PeakShavingConfig,
    _split,
)

MW = 1.0e6


def _unit(name: str, cat: str, ports: dict[str, tuple[str, float]], **kw: Any) -> UnitObs:
    return UnitObs(
        name=name,
        type=kw.pop("type", "X"),
        category=cat,
        state=kw.pop("state", "RUN"),
        state_label="",
        mode=kw.pop("mode", "P"),
        role="following",
        locked=None,
        ports={p: PortObs(bus, pw, 0.0, 0.0) for p, (bus, pw) in ports.items()},
        p_loss_w=0.0,
        flags={},
        soc=kw.pop("soc", None),
        soh=None,
        temp_c=None,
        k_eol=None,
        fc_state=None,
        n_starts=None,
        capability=kw.pop("capability", {}),
        margins={},
        rating_w=kw.pop("rating_w", None),
        output_port=kw.pop("output_port", None),
    )


def _bus(name: str) -> BusObs:
    return BusObs(
        name, "DC", 1.0, 800.0, None, 0.0, 0.0, True, 0.0, 0.0, BusBase("DC", 800.0, MW, None)
    )


def plant(
    p_g: float,
    p_b: float = 0.0,
    soc: float = 0.5,
    k: int = 5,
    conv_window: tuple[float, float] = (-MW, MW),
    batt_window: tuple[float, float] = (-MW, MW),
    extra: dict[str, UnitObs] | None = None,
) -> Observation:
    """Genset delivering p_g, converter delivering p_b at LV (negative: charging)."""
    units = {
        "g": _unit("g", "producer", {"ac": ("GEN", -p_g)}, rating_w=MW),
        "c": _unit(
            "c",
            "converter",
            {"dc_in": ("ESS", p_b), "dc_out": ("LV", -p_b)},
            rating_w=MW,
            output_port="dc_out",
            capability={"dc_out": conv_window},
        ),
        "b": _unit("b", "storage", {"dc": ("ESS", -p_b)}, soc=soc, capability={"dc": batt_window}),
    }
    units.update(extra or {})
    return Observation(
        t_s=float(k),
        k=k,
        age_s=1.0,
        buses={n: _bus(n) for n in ("GEN", "LV", "ESS")},
        units=units,
        pms=PmsObs("NONE", None, "", "", ()),
        kpis=KpiObs({}, {}, 60.0),
        results=(),
    )


@dataclass
class FakeRefs:
    sent: list[tuple[str, float]] = field(default_factory=list)

    def p_out(self, role: str, p_pu: float) -> None:
        self.sent.append((role, p_pu))


@dataclass
class FakeRates:
    eems_period_s: float = 1.0


class FakeIO:
    def __init__(self, names: set[str]) -> None:
        self.roles = Roles({}, {}, frozenset(names))
        self.refs = FakeRefs()
        self.rates = FakeRates()
        self.obs: Observation | None = None
        self.objectives = None

    def observe(self) -> Observation:
        assert self.obs is not None
        return self.obs


def strategy(**cfg: Any) -> tuple[GensetPeakShaving, FakeIO]:
    base: dict[str, Any] = {"groups": [{"name": "grp", "gensets": ["g"], "bess_converters": ["c"]}]}
    base.update(cfg)
    io = FakeIO({"g", "c", "b", "afe"})
    s = GensetPeakShaving(PeakShavingConfig.model_validate(base), io)  # type: ignore[arg-type]
    return s, io


def run(s: GensetPeakShaving, io: FakeIO, obs: Observation) -> dict[str, float]:
    io.refs.sent.clear()
    io.obs = obs
    return dict(s.step(obs.t_s))


def prime(s: GensetPeakShaving, io: FakeIO, obs: Observation) -> None:
    """One run so that the genset counts as online (RUN at the previous run as well)."""
    run(s, io, obs)


def test_shaving_reference_by_hand() -> None:
    """l = 0.9 > 0.85: P* = 0 + 0.8 (0.9 - 0.8) MW = 80 kW, p_out 0.08 pu."""
    s, io = strategy(recharge={"enabled": False})
    prime(s, io, plant(0.5 * MW))
    m = run(s, io, plant(0.9 * MW))
    assert m["grp.load_pu"] == pytest.approx(0.9, rel=1e-12)
    assert m["grp.mode"] == 1.0
    assert m["grp.p_ref_w"] == pytest.approx(80.0e3, rel=1e-12)
    assert io.refs.sent == [("c", pytest.approx(0.08, rel=1e-12))]


def test_hysteresis_holds_then_releases() -> None:
    """Active below start: 80 kW + 0.8 (0.83 - 0.80) MW = 104 kW; then 104 kW + 0.8 (0.70 - 0.80)
    MW = 24 kW; then 24 kW + 0.8 (0.60 - 0.80) MW < 0: released, no reference."""
    s, io = strategy(recharge={"enabled": False})
    prime(s, io, plant(0.5 * MW))
    run(s, io, plant(0.9 * MW))
    assert run(s, io, plant(0.83 * MW, p_b=80.0e3))["grp.p_ref_w"] == pytest.approx(104.0e3)
    assert run(s, io, plant(0.70 * MW, p_b=104.0e3))["grp.p_ref_w"] == pytest.approx(24.0e3)
    m = run(s, io, plant(0.60 * MW, p_b=24.0e3))
    assert (m["grp.mode"], m["grp.p_ref_w"], io.refs.sent) == (0.0, 0.0, [])
    # Below start and not active: nothing.
    assert run(s, io, plant(0.84 * MW))["grp.mode"] == 0.0


def test_recharge_limited_by_target_and_soc_gain() -> None:
    """l = 0.5 < 0.6: want 0.8 (0.65 - 0.5) MW = 120 kW; windows p_max 0.2 MW, k_soc 10 (0.6 -
    0.59) MW = 100 kW: charge 100 kW (p_out -0.1). With SoC 0.5 the target limit binds: 120 kW."""
    s, io = strategy()
    prime(s, io, plant(0.5 * MW, soc=0.59))
    m = run(s, io, plant(0.5 * MW, soc=0.59))
    assert (m["grp.mode"], m["grp.p_ref_w"]) == (-1.0, pytest.approx(-100.0e3, rel=1e-12))
    assert io.refs.sent == [("c", pytest.approx(-0.1, rel=1e-12))]
    s, io = strategy()
    prime(s, io, plant(0.5 * MW, soc=0.5))
    assert run(s, io, plant(0.5 * MW, soc=0.5))["grp.p_ref_w"] == pytest.approx(-120.0e3)


def test_soc_gates_and_storage_window() -> None:
    s, io = strategy(recharge={"enabled": False})
    prime(s, io, plant(0.5 * MW, soc=0.30))
    m = run(s, io, plant(0.9 * MW, soc=0.30))  # at min_support: no discharge window
    assert (m["grp.p_ref_w"], io.refs.sent) == (0.0, [])
    s, io = strategy()
    prime(s, io, plant(0.5 * MW, soc=0.78))
    assert (
        run(s, io, plant(0.5 * MW, soc=0.78))["grp.p_ref_w"] == 0.0
    )  # above soc_target: no charge
    # Discharge window: eta_assumed x battery window 50 kW = 45 kW.
    s, io = strategy(recharge={"enabled": False})
    prime(s, io, plant(0.5 * MW))
    m = run(s, io, plant(0.9 * MW, batt_window=(-50.0e3, MW)))
    assert m["grp.p_ref_w"] == pytest.approx(45.0e3, rel=1e-12)


def test_split_headroom_and_equal() -> None:
    assert _split(200.0, [300.0, 100.0], "headroom") == pytest.approx([150.0, 50.0])
    assert _split(200.0, [300.0, 100.0], "equal") == pytest.approx([100.0, 100.0])
    assert _split(200.0, [300.0, 50.0], "equal") == pytest.approx([150.0, 50.0])
    assert _split(0.0, [1.0, 1.0], "equal") == [0.0, 0.0]


def test_hold_off_and_online_consistency() -> None:
    afe_ok = {"afe": _unit("afe", "converter", {})}
    afe_fault = {"afe": _unit("afe", "converter", {}, state="FAULT")}
    s, io = strategy(hold_off_units=["afe"], recharge={"enabled": False})
    prime(s, io, plant(0.5 * MW, extra=afe_ok))
    assert run(s, io, plant(0.9 * MW, extra=afe_ok))["grp.mode"] == 1.0
    m = run(s, io, plant(0.9 * MW, extra=afe_fault))
    assert (m["grp.mode"], io.refs.sent) == (0.0, [])
    # A genset that was not RUN at the previous run is not online yet (no reference).
    s, io = strategy(recharge={"enabled": False})
    ready = _unit("g", "producer", {"ac": ("GEN", 0.0)}, state="READY", rating_w=MW)
    run(s, io, plant(0.0, extra={"g": ready}))
    m = run(s, io, plant(0.9 * MW))
    assert (m["grp.load_pu"], io.refs.sent) == (0.0, [])
    assert run(s, io, plant(0.9 * MW))["grp.mode"] == 1.0


def test_load_ramp_limits_release() -> None:
    """Release from 300 kW at 0.05 pu/s of 1 MW, T 1 s: 250 kW, then 200 kW."""
    s, io = strategy(recharge={"enabled": False}, load_ramp_pu_per_s=0.05)
    prime(s, io, plant(0.5 * MW))
    run(s, io, plant(0.9 * MW))
    assert run(s, io, plant(0.5 * MW, p_b=300.0e3))["grp.p_ref_w"] == pytest.approx(250.0e3)
    assert run(s, io, plant(0.5 * MW, p_b=250.0e3))["grp.p_ref_w"] == pytest.approx(200.0e3)


def test_config_validation() -> None:
    g = [{"name": "grp", "gensets": ["g"], "bess_converters": ["c"]}]
    with pytest.raises(ValidationError, match="target_pu must not exceed"):
        PeakShavingConfig.model_validate(
            {"groups": g, "shaving": {"start_pu": 0.8, "target_pu": 0.9}}
        )
    with pytest.raises(ValidationError, match="extra"):
        PeakShavingConfig.model_validate({"groups": g, "bess": {}})
    with pytest.raises(ValidationError, match="one group only"):
        PeakShavingConfig.model_validate({"groups": [*g, {**g[0], "name": "b"}]})
    io = FakeIO({"g", "c"})
    cfg = PeakShavingConfig.model_validate({"groups": [{**g[0], "gensets": ["nope"]}]})
    with pytest.raises(ValueError, match="unknown units"):
        GensetPeakShaving(cfg, io)  # type: ignore[arg-type]
