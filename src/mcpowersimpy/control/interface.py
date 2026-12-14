"""Command interface between the EEMS and the engine (WP1 decision D5, WP5).

An EEMS strategy (``control.eems``) runs every ``every_n_steps`` plant steps, before the network
balance, and acts only through commands, collected per run in ``Commands``:

- ``follow(unit, p_w)``: ``P``-mode follower with the port-power reference p_w at ``ref_port``;
- ``follow_current(unit, i_a)``: ``I``-mode follower with the current reference i_a (A), with the
  quantity and sign of the type's ``i_set_a`` (for example the control-port current of
  ``DcDcConverter``, i_lvdc of ``FcLvdcConv``);
- ``limit(unit, port, p_min_w, p_max_w)``: restrict the power window of a port;
- ``tap(unit, tap_index)``: tap position of a unit with a tap changer (``AcTransformer``, WP4),
  clipped by the unit to its tap range;
- ``voltage(unit, v_pu, f_pu)``: voltage (and frequency) setpoint of a unit in a balancing mode
  (WP5, the EEMS v* reference).

Commands hold until the next EEMS run; the engine then restores the configured modes,
references, taps and limits before the strategy acts again. Unit parameters are never changed.

``bus_demand_w`` is the base demand per bus used by the measurement layer and the forecaster:

    demand_w(bus) = sum of the load references at the bus, clipped at 0
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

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
    OFF or STANDBY, at their reference ports, clipped at 0."""
    demand: dict[str, float] = {b: 0.0 for b in network.buses}
    for u in network.units.values():
        if u.category is not Category.CONSUMER or not u.is_running:
            continue
        if u.mode in (Mode.OFF, Mode.STANDBY):
            continue
        port = u.ref_port()
        demand[u.port_buses[port]] += u.reference(ctx).p_w
    return {b: max(0.0, p) for b, p in demand.items()}
