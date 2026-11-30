"""Build the network of a validated schema v1 scenario.

``build_network`` instantiates buses, ties and units from the registry and runs the topology
check of the initial state (one balancing set per energised island, no passive mesh, sharing
rule defined; ``core.network.Network.check``).
"""

from __future__ import annotations

import warnings

from mcpowersimpy.config.schema import Scenario
from mcpowersimpy.core.contract import BusState, Droop, PortFlow, Unit
from mcpowersimpy.core.lifecycle import Lifecycle, LifecycleTimers
from mcpowersimpy.core.network import Network, Tie
from mcpowersimpy.core.per_unit import PUBase
from mcpowersimpy.core.registry import UnitRegistry, default_registry
from mcpowersimpy.core.solver import SolverSettings


def build_units(scenario: Scenario, registry: UnitRegistry | None = None) -> list[Unit]:
    reg = registry or default_registry()
    bus_kind = {b.name: b.kind for b in scenario.buses}
    units: list[Unit] = []
    for spec in scenario.units:
        ut = reg.get(spec.type)
        ports = dict(spec.ports or {})
        port_kinds = {p.name: bus_kind[ports[p.name]] for p in ut.ports if p.kind is None}
        lc = Lifecycle(
            initial=spec.lifecycle.initial,
            timers=LifecycleTimers(spec.lifecycle.precharge_s, spec.lifecycle.stopping_s),
        )
        ref = spec.reference
        units.append(
            ut.cls(
                spec.name,
                ports,
                mode=spec.mode,
                params=spec.params,
                lifecycle=lc,
                shed_priority=spec.shed_priority,
                curtail_priority=spec.curtail_priority,
                balance_priority=spec.balance_priority,
                droop=None if spec.droop is None else Droop(spec.droop.k_w, spec.droop.p0_w),
                v_ref_pu=spec.v_ref_pu,
                f_ref_pu=spec.f_ref_pu,
                reference=None if ref is None else PortFlow(ref.p_w, ref.q_var),
                port_kinds=port_kinds or None,
                regulated_port=spec.regulated_port,
            )
        )
    return units


def build_network(
    scenario: Scenario, registry: UnitRegistry | None = None, check: bool = True
) -> Network:
    """Instantiate the network; with ``check`` raise ``TopologyError`` on topology problems."""
    buses = [
        BusState(b.name, b.kind, PUBase(s_base_va=b.s_base_va, v_base_v=b.v_base_v), b.f_base_hz)
        for b in scenario.buses
    ]
    ties = [Tie(t.name, t.bus_a, t.bus_b, t.closed) for t in scenario.ties]
    net = Network(buses, build_units(scenario, registry), ties)
    for u in net.units.values():  # unit checks that need the whole network
        for msg in u.network_warnings(net):
            warnings.warn(msg, stacklevel=2)
    if check:
        net.check()
    return net


def solver_settings(scenario: Scenario) -> SolverSettings:
    s = scenario.runtime.solver
    return SolverSettings(tol_pu=s.tol_pu, max_iter=s.max_iter, slack_tol_pu=s.slack_tol_pu)
