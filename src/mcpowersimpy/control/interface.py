"""Supervisor interface of the v1 engine (WP1 decision D5).

A supervisor (PMS/EEMS) runs every ``every_n_steps`` plant steps, before the network balance. It
reads the plant through a ``SupervisorView`` and acts only through commands:

- ``limit_output(unit, p_max_pu)``: cap the power a converter delivers at its output port
  (regulated port), p_max_pu on the S_base of that port's bus;
- ``follow_output(unit, p_pu)``: make the unit a ``P``-mode follower delivering p_pu at its output
  port (p_pu < 0 reverses the flow); the island of that port is then balanced by the other units
  of its balancing set;
- ``follow(unit, p_w)``: ``P``-mode follower with the port-power reference p_w at ``ref_port``;
- ``set_current(unit, i_a)``: ``I``-mode follower with the current reference i_a (A), with the
  quantity and sign of the type's ``i_set_a`` (for example the control-port current of
  ``DcDcConverter``, i_lvdc of ``FcLvdcConv``);
- ``set_tap(unit, tap_index)``: tap position of a unit with a tap changer (``AcTransformer``,
  WP4), clipped by the unit to its tap range;
- ``Commands.voltage(unit, v_pu, f_pu)``: voltage (and frequency) setpoint of a unit in a
  balancing mode (WP5, the EEMS v* reference).

Since WP5 the strategies are ``EemsStrategy`` classes (``control.eems``); this view is the
legacy interface used by the baseline functions (``EemsIO.view``). With a measurement layer
(``supervisor.observation``), ``soc()`` and ``demand_w()`` return measured values.

Commands hold until the next supervisor run; the engine then restores the configured modes,
references, taps and limits before the supervisor acts again. Unit parameters are never changed.

Units and buses are addressed by role: ``units`` maps a role (for example ``dab``) to a unit
name and ``bus_roles`` maps a role (for example ``lvdc``) to a bus name, both from the scenario.
No bus or unit name is fixed in the supervisor code.

Supervisory estimates (read-only):

    demand_w(bus) = sum of the load references at the bus, clipped at 0 (v0.1 base demand)
    eta_at(unit, p_pu) = efficiency of a two-port at |p_pu| on its efficiency axis
    battery_range_w(battery) = (p_min, p_max) of the battery power from its power, SoC and
                               current limits, without the current ramp
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from mcpowersimpy.core.contract import (
    BALANCING_MODES,
    Category,
    Mode,
    PortFlow,
    StepContext,
    Unit,
)
from mcpowersimpy.core.network import Network


@dataclass
class Commands:
    """Commands of one supervisor run: power or current references and limits per unit.

    A unit holds at most one reference command per run; the last of ``follow`` and
    ``follow_current`` wins.
    """

    references: dict[str, PortFlow] = field(default_factory=dict)
    current_references: dict[str, float] = field(default_factory=dict)
    limits: dict[str, list[tuple[str, float, float]]] = field(default_factory=dict)
    taps: dict[str, float] = field(default_factory=dict)
    voltages: dict[str, tuple[float, float | None]] = field(default_factory=dict)
    # Commands issued in this run by kind (p, i, limit, tap, v), also when a later command of
    # the same unit replaces one (WP5: kpis.eems).
    issued: Counter[str] = field(default_factory=Counter)

    def follow(self, unit: Unit, p_w: float, q_var: float = 0.0) -> None:
        if not (math.isfinite(p_w) and math.isfinite(q_var)):
            raise ValueError(f"unit '{unit.name}': non-finite reference command")
        if Mode.P not in unit.modes:
            raise ValueError(f"unit '{unit.name}' has no mode P for a reference command")
        self.current_references.pop(unit.name, None)
        self.references[unit.name] = PortFlow(float(p_w), float(q_var))
        self.issued["p"] += 1

    def follow_current(self, unit: Unit, i_a: float) -> None:
        """Mode ``I`` with the current reference i_a (quantity and sign of the type's
        ``i_set_a``)."""
        if not math.isfinite(i_a):
            raise ValueError(f"unit '{unit.name}': non-finite current reference command")
        if Mode.I not in unit.modes:
            raise ValueError(f"unit '{unit.name}' has no mode I for a current reference")
        self.references.pop(unit.name, None)
        self.current_references[unit.name] = float(i_a)
        self.issued["i"] += 1

    def tap(self, unit: Unit, tap_index: float) -> None:
        """Tap position (units with ``set_tap`` and a ``tap`` state, e.g. ``AcTransformer``)."""
        if not math.isfinite(tap_index):
            raise ValueError(f"unit '{unit.name}': non-finite tap command")
        if not callable(getattr(unit, "set_tap", None)) or not hasattr(unit, "tap"):
            raise ValueError(f"unit '{unit.name}' has no tap changer")
        self.taps[unit.name] = float(tap_index)
        self.issued["tap"] += 1

    def limit(
        self, unit: Unit, port: str, p_min_w: float = -math.inf, p_max_w: float = math.inf
    ) -> None:
        unit.port_spec(port)
        self.limits.setdefault(unit.name, []).append((port, float(p_min_w), float(p_max_w)))
        self.issued["limit"] += 1

    def voltage(self, unit: Unit, v_pu: float, f_pu: float | None = None) -> None:
        """Balancing setpoint v_ref_pu (and f_ref_pu on AC) until the next supervisor run."""
        if not math.isfinite(v_pu) or v_pu <= 0.0 or (f_pu is not None and not f_pu > 0.0):
            raise ValueError(f"unit '{unit.name}': setpoint must be finite and positive")
        if f_pu is not None and not math.isfinite(f_pu):
            raise ValueError(f"unit '{unit.name}': setpoint must be finite and positive")
        if unit.mode not in BALANCING_MODES:
            raise ValueError(f"unit '{unit.name}' is not in a balancing mode ({unit.mode.value})")
        self.voltages[unit.name] = (float(v_pu), None if f_pu is None else float(f_pu))
        self.issued["v"] += 1

    def __bool__(self) -> bool:
        return bool(
            self.references or self.current_references or self.limits or self.taps or self.voltages
        )


def bus_demand_w(network: Network, ctx: StepContext) -> dict[str, float]:
    """Base demand per bus: the sum of the references of the running consumers that are not
    OFF or STANDBY, at their reference ports, clipped at 0 (v0.1 base demand)."""
    demand: dict[str, float] = {b: 0.0 for b in network.buses}
    for u in network.units.values():
        if u.category is not Category.CONSUMER or not u.is_running:
            continue
        if u.mode in (Mode.OFF, Mode.STANDBY):
            continue
        port = u.ref_port()
        demand[u.port_buses[port]] += u.reference(ctx).p_w
    return {b: max(0.0, p) for b, p in demand.items()}


class SupervisorView:
    """Read access to the plant for one supervisor run, plus the command methods."""

    def __init__(
        self,
        network: Network,
        ctx: StepContext,
        unit_roles: Mapping[str, str],
        bus_roles: Mapping[str, str],
        commands: Commands,
        measure: Callable[[str, float], float] | None = None,
        demand_w_by_bus: Mapping[str, float] | None = None,
    ) -> None:
        self.net = network
        self.ctx = ctx
        self.t_s = ctx.t_s
        self.dt_s = ctx.dt_s
        self.unit_roles = dict(unit_roles)
        self.bus_roles = dict(bus_roles)
        self.commands = commands
        # Measurement layer (WP5): measured value of a signal from its raw value.
        self.measure = measure
        self.demand_w_by_bus = (
            dict(demand_w_by_bus) if demand_w_by_bus is not None else bus_demand_w(network, ctx)
        )

    # -- lookup ------------------------------------------------------------------------------

    def unit(self, role: str, default: str | None = None) -> Unit | None:
        """Unit of a role (``units`` mapping), else the unit named ``default``, else None."""
        name = self.unit_roles.get(role, default)
        return self.net.units.get(name) if name is not None else None

    def bus(self, role: str) -> str | None:
        return self.bus_roles.get(role)

    def demand_w(self, bus: str | None) -> float:
        if bus is None:
            return 0.0
        raw = self.demand_w_by_bus.get(bus, 0.0)
        return raw if self.measure is None else self.measure(f"bus.{bus}.demand_w", raw)

    def s_base(self, bus: str) -> float:
        return self.net.buses[bus].base.s_base_va

    @staticmethod
    def output_port(unit: Unit) -> str:
        """Class default output port (``Unit.output_port``), independent of the mode."""
        return unit.output_port()

    @staticmethod
    def input_port(unit: Unit) -> str:
        out = unit.output_port()
        others = [p.name for p in unit.ports if p.name != out]
        if len(others) != 1:
            raise ValueError(f"unit '{unit.name}' is not a two-port")
        return others[0]

    def output_bus(self, unit: Unit) -> str:
        return unit.port_buses[self.output_port(unit)]

    def input_bus(self, unit: Unit) -> str:
        return unit.port_buses[self.input_port(unit)]

    # -- supervisory estimates ---------------------------------------------------------------

    @staticmethod
    def p_max_pu(unit: Unit, default: float = 1.0) -> float:
        """Configured static output limit (parameter ``p_max_pu``)."""
        v = unit.params.get("p_max_pu", default)
        return float(default if v is None else v)

    def eta_at(self, unit: Unit | None, p_pu: float) -> float:
        """Efficiency of a two-port at |p_pu| (per unit on its efficiency-axis bus)."""
        if unit is None:
            return 1.0
        eta_axis = getattr(unit, "eta_axis", None)
        if eta_axis is None:
            return 1.0
        s = unit.port_buses[unit.axis_port]  # type: ignore[attr-defined]
        eta = float(eta_axis(self.ctx, abs(p_pu) * self.s_base(s)))
        return max(1.0e-6, min(eta, 1.0))

    def battery_range_w(self, battery: Unit) -> tuple[float, float]:
        rng = getattr(battery, "power_range_w", None)
        if rng is None:
            cap = battery.capability(self.ctx)[battery.output_port()]
            return -cap.p_max_w, -cap.p_min_w
        return rng(self.ctx)

    def battery_discharge_w(self, battery: Unit) -> float:
        return max(0.0, self.battery_range_w(battery)[1])

    def battery_charge_w(self, battery: Unit) -> float:
        return max(0.0, -self.battery_range_w(battery)[0])

    def soc(self, battery: Unit | None, default: float = 1.0) -> float:
        if battery is None:
            return default
        raw = float(getattr(battery, "soc", default))
        if self.measure is None:
            return raw
        return self.measure(f"unit.{battery.name}.soc", raw)

    def reverse_cap_pu(self, unit: Unit) -> float:
        """Reverse-flow output magnitude limit of a converter (per unit on its output bus)."""
        fn = getattr(unit, "reverse_cap_pu", None)
        if fn is not None:
            return max(0.0, float(fn(self.ctx)))
        cap = unit.capability(self.ctx)[self.output_port(unit)]
        return max(0.0, cap.p_max_w) / self.s_base(self.output_bus(unit))

    # -- commands ----------------------------------------------------------------------------

    def limit_output(self, unit: Unit, p_max_pu: float) -> None:
        """Cap the delivered output power at p_max_pu * S_base (forward direction)."""
        s = self.s_base(self.output_bus(unit))
        self.commands.limit(unit, self.output_port(unit), p_min_w=-max(0.0, p_max_pu) * s)

    def follow_output(self, unit: Unit, p_pu: float) -> None:
        """P-mode reference: deliver p_pu at the output port (p_pu < 0: draw from that bus)."""
        if unit.ref_port() != self.output_port(unit):
            raise ValueError(f"unit '{unit.name}': reference port is not the output port")
        self.commands.follow(unit, -p_pu * self.s_base(self.output_bus(unit)))

    def follow(self, unit: Unit, p_w: float) -> None:
        self.commands.follow(unit, p_w)

    def set_current(self, unit: Unit, i_a: float) -> None:
        """Mode ``I`` with the current reference i_a (A; quantity and sign of ``i_set_a``)."""
        self.commands.follow_current(unit, i_a)

    def set_tap(self, unit: Unit, tap_index: float) -> None:
        """Tap position until the next supervisor run (then the configured tap is restored)."""
        self.commands.tap(unit, tap_index)


def merged_config(spec: Any) -> dict[str, Any]:
    """Supervisor settings as one dict: ``config`` plus ``type`` and ``units``."""
    cfg = dict(spec.config)
    cfg["type"] = spec.type
    cfg["units"] = dict(spec.units)
    cfg.setdefault("enabled", True)
    return cfg
