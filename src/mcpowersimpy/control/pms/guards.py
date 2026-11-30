"""Guard evaluation of the PMS (WP4; D4.2 Sec. 5.2.1 guards and permissives).

A guard reads the plant as it is when the PMS acts in a step: lifecycle states and tie states
as they are now (after the timeline events of the step), the energised state and setpoints of
the buses from the present topology, and the channels of the last committed step (``signal``).

    state:  lifecycle state of the unit (every unit of ``units``) in ``in``
    tie:    tie closed (open) as required
    bus:    bus energised by a running balancing unit (L1) or not, as required; with ``v_pu``
            or ``f_pu``: |v_bus - v_pu| <= tol_pu and |f_bus - f_pu| <= tol_pu, where v_bus and
            f_bus are the setpoints held by the balancing unit (D4.2 voltage windows at L1)
    signal: min <= channel <= max on the last committed step; false before the first step

At L1 bus voltages are the balancing setpoints, so a voltage window reduces to "energised and
setpoint inside the window"; the ramp of the bus voltage is represented by the precharge timer
of the unit that forms it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from mcpowersimpy.config.schema import GuardSpec
from mcpowersimpy.core.contract import PortKind
from mcpowersimpy.core.network import Network, Topology


@dataclass
class PlantView:
    """What the guards read in one step: the network and the last committed row."""

    net: Network
    row: Mapping[str, float] = field(default_factory=dict)

    def topology(self) -> Topology:
        topo = self.net.topology()
        self.net.apply_bus_voltages(topo)
        return topo

    def energised(self, bus: str) -> bool:
        topo = self.topology()
        isl = topo.island(topo.island_of_bus[bus])
        return bool(isl.balancing)


def guard_text(g: GuardSpec) -> str:
    if g.state is not None:
        return f"state {g.state.names} in {[s.value for s in g.state.in_]}"
    if g.tie is not None:
        return f"tie {g.tie.name} {'closed' if g.tie.closed else 'open'}"
    if g.bus is not None:
        return f"bus {g.bus.name} {'energised' if g.bus.energised else 'dead'}"
    s = g.signal
    assert s is not None
    return f"signal {s.channel} in [{s.min}, {s.max}]"


def holds(g: GuardSpec, view: PlantView) -> bool:
    """True if guard ``g`` holds on ``view``."""
    net = view.net
    if g.state is not None:
        allowed = set(g.state.in_)
        return all(net.units[n].lifecycle.state in allowed for n in g.state.names)
    if g.tie is not None:
        return net.ties[g.tie.name].closed is g.tie.closed
    if g.bus is not None:
        b = g.bus
        live = view.energised(b.name)
        if live is not b.energised:
            return False
        if not live:
            return True
        bus = net.buses[b.name]
        if b.v_pu is not None and abs(bus.v_pu - b.v_pu) > b.tol_pu:
            return False
        if b.f_pu is not None and bus.kind is PortKind.AC and abs(bus.f_pu - b.f_pu) > b.tol_pu:
            return False
        return True
    s = g.signal
    assert s is not None
    if s.channel not in view.row:
        return False
    v = float(view.row[s.channel])
    return (s.min is None or v >= s.min) and (s.max is None or v <= s.max)


def first_failing(guards: Iterable[GuardSpec], view: PlantView) -> GuardSpec | None:
    """The first guard that does not hold (None: all hold)."""
    for g in guards:
        if not holds(g, view):
            return g
    return None


def signal_channels(guards: Iterable[GuardSpec]) -> set[str]:
    return {g.signal.channel for g in guards if g.signal is not None}
