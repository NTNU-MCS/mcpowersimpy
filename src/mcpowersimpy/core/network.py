"""Network topology at L1: nodes, islands, balancing sets, passive trees and ties.

Definitions:

- **Node:** buses joined by closed ties (zero impedance at L1).
- **Island:** nodes joined by running passive two-ports (transformers, cables). The passive
  elements of an island must form a tree; passive meshes need impedance-based load flow and are
  outside L1 (WP1 decision D8). Loops through controlled converters are allowed.
- **Balancing set:** the running units in a balancing mode (``Vdc``, ``Vf``, ``droop``) whose
  regulated port is attached to the island. Sharing rule: ``single`` (one unit), ``priority``
  (all units carry distinct ``balance_priority``), ``droop`` (all units in mode ``droop`` with a
  ``Droop`` law), ``none`` (no unit).
- **Root bus:** the regulated bus of the first balancing unit (else the first bus by name).
  The island residual and its unserved or curtailed power are booked there.
- **Downstream:** island K is downstream of island J when a balancing unit of K draws from J
  through another port. Shedding in J may act on followers in J and downstream of J.

Bus voltage at L1: every bus of an island with a balancing set is held at the setpoint of its
first balancing unit (per unit; ideal ratio across passive elements).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

from mcpowersimpy.core.contract import BALANCING_MODES, BusState, Mode, PortKind, Unit

NO_POWER_MODES = frozenset({Mode.OFF, Mode.STANDBY})


class TopologyError(ValueError):
    """Invalid network configuration or topology."""


@dataclass(frozen=True)
class Tie:
    """Bus tie breaker between two buses of the same kind (zero impedance at L1)."""

    name: str
    bus_a: str
    bus_b: str
    closed: bool = True


@dataclass(frozen=True)
class TreeEdge:
    """Passive two-port in an island tree: ``child_port`` attaches to the child node."""

    unit: Unit
    child_port: str
    parent_port: str


@dataclass(frozen=True)
class TieEdge:
    """Closed tie in a node spanning tree; power flows from the parent to ``child_bus``."""

    tie: Tie
    child_bus: str
    parent_bus: str


@dataclass
class Island:
    name: str
    kind: PortKind
    buses: tuple[str, ...]
    root_bus: str
    balancing: tuple[Unit, ...]
    rule: str
    # Passive tree edges, leaf-first.
    tree: tuple[TreeEdge, ...]
    # Node of each child edge: buses of the child node (for the node sum).
    tree_nodes: tuple[tuple[str, ...], ...]
    energised: bool


@dataclass
class Topology:
    key: tuple
    node_of_bus: dict[str, str]
    nodes: dict[str, tuple[str, ...]]
    islands: list[Island]
    island_of_bus: dict[str, str]
    # Closed ties per node in a spanning tree, leaf-first; ties outside the tree carry no power.
    tie_trees: dict[str, tuple[TieEdge, ...]]
    downstream: dict[str, set[str]]
    problems: list[str] = field(default_factory=list)

    def island(self, name: str) -> Island:
        for isl in self.islands:
            if isl.name == name:
                return isl
        raise KeyError(name)

    def downstream_closure(self, island: str) -> set[str]:
        """Island and all islands downstream of it."""
        seen = {island}
        stack = [island]
        while stack:
            for nxt in self.downstream.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen


class _UnionFind:
    def __init__(self, items: Iterable[str]) -> None:
        self.parent = {i: i for i in items}

    def find(self, x: str) -> str:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if rb < ra:
            ra, rb = rb, ra
        self.parent[rb] = ra
        return True


def role(unit: Unit) -> str:
    """Network role of a unit in the present step: off, passive, balancing or follower."""
    if not unit.is_running or unit.mode in NO_POWER_MODES:
        return "off"
    if unit.mode is Mode.PASSIVE:
        return "passive"
    if unit.mode in BALANCING_MODES:
        return "balancing"
    return "follower"


class Network:
    """Buses, units and ties of one system; builds the topology of the present state.

    Canonical unit order (WP8): ``units`` holds the units in name order, so the network
    balance, the commit and every sum over units run in an order independent of the order in
    the scenario file (results are bit-identical under any permutation of the units list).
    ``declared_order`` keeps the scenario order for the outputs (time-series columns, unit
    information, report tables).
    """

    def __init__(
        self, buses: Iterable[BusState], units: Iterable[Unit], ties: Iterable[Tie] = ()
    ) -> None:
        self.buses: dict[str, BusState] = {}
        for b in buses:
            if b.name in self.buses:
                raise TopologyError(f"duplicate bus '{b.name}'")
            self.buses[b.name] = b
        self.units: dict[str, Unit] = {}
        declared: list[str] = []
        for u in units:
            if u.name in self.units:
                raise TopologyError(f"duplicate unit '{u.name}'")
            self.units[u.name] = u
            declared.append(u.name)
            for spec in u.ports:
                bus = u.port_buses[spec.name]
                if bus not in self.buses:
                    raise TopologyError(f"unit '{u.name}' port '{spec.name}': unknown bus '{bus}'")
                if self.buses[bus].kind is not spec.kind:
                    raise TopologyError(
                        f"unit '{u.name}' port '{spec.name}' ({spec.kind.value}) on "
                        f"{self.buses[bus].kind.value} bus '{bus}'"
                    )
        self.units = {n: self.units[n] for n in sorted(self.units)}
        self.declared_order: tuple[str, ...] = tuple(declared)
        self.ties: dict[str, Tie] = {}
        for t in ties:
            if t.name in self.ties:
                raise TopologyError(f"duplicate tie '{t.name}'")
            for bus in (t.bus_a, t.bus_b):
                if bus not in self.buses:
                    raise TopologyError(f"tie '{t.name}': unknown bus '{bus}'")
            if t.bus_a == t.bus_b:
                raise TopologyError(f"tie '{t.name}' connects bus '{t.bus_a}' to itself")
            if self.buses[t.bus_a].kind is not self.buses[t.bus_b].kind:
                raise TopologyError(f"tie '{t.name}' joins buses of different kind")
            self.ties[t.name] = t
        # (unit, port) pairs attached to each bus.
        self.ports_at_bus: dict[str, list[tuple[Unit, str]]] = {b: [] for b in self.buses}
        for u in self.units.values():
            for spec in u.ports:
                self.ports_at_bus[u.port_buses[spec.name]].append((u, spec.name))
            u.attach(self.buses)

    def set_tie(self, name: str, closed: bool) -> None:
        """Open or close a tie (topology command)."""
        t = self.ties[name]
        self.ties[name] = Tie(t.name, t.bus_a, t.bus_b, bool(closed))

    def state_key(self) -> tuple:
        """Tie states, modes, roles and regulated-port choices: the topology is a pure
        function of this key."""
        return (
            tuple(sorted(t.name for t in self.ties.values() if t.closed)),
            tuple(
                (u.name, u.mode.value, role(u), u.port_override or "") for u in self.units.values()
            ),
        )

    def topology(self) -> Topology:
        """Topology for the present tie states, modes and lifecycle states (cached by key)."""
        key = self.state_key()
        cached = getattr(self, "_topo_cache", None)
        if cached is not None and cached.key == key:
            return cached
        topo = _build(self)
        self._topo_cache = topo
        return topo

    def check(self) -> Topology:
        """Build the topology and raise ``TopologyError`` listing all problems."""
        topo = self.topology()
        if topo.problems:
            raise TopologyError("; ".join(topo.problems))
        return topo

    def apply_bus_voltages(self, topo: Topology) -> None:
        """Hold every bus of an island at the setpoint of its first balancing unit (L1)."""
        for isl in topo.islands:
            if not isl.balancing:
                continue
            sp = isl.balancing[0].voltage_setpoint()
            for b in isl.buses:
                bus = self.buses[b]
                bus.v_pu = sp.v_ref_pu
                if bus.kind is PortKind.AC and sp.f_ref_pu is not None:
                    bus.f_pu = sp.f_ref_pu


def _sharing_rule(isl_name: str, units: list[Unit], problems: list[str]) -> tuple[list[Unit], str]:
    if not units:
        return units, "none"
    if len(units) == 1:
        return units, "single"
    if all(u.mode is Mode.DROOP for u in units):
        missing = [u.name for u in units if u.droop is None]
        if missing:
            problems.append(f"island '{isl_name}': droop units without droop law {missing}")
        return sorted(units, key=lambda u: u.name), "droop"
    if any(u.mode is Mode.DROOP for u in units):
        problems.append(
            f"island '{isl_name}': droop units mixed with other balancing units "
            f"{sorted(u.name for u in units)}"
        )
    elif any(u.port_spec(u.regulated_port()).kind is PortKind.AC for u in units):
        # Two voltage sources forming one AC bus need a sharing law (PowerSysSim Sec. 1.4,
        # 2.3.3): droop or isochronous, not a priority order (WP4).
        problems.append(
            f"AC island '{isl_name}': several grid-forming units {sorted(u.name for u in units)} "
            "need droop (or isochronous) sharing"
        )
    prios = [u.balance_priority for u in units]
    if any(p is None for p in prios) or len(set(prios)) != len(prios):
        problems.append(
            f"island '{isl_name}': several balancing units {sorted(u.name for u in units)} "
            "need distinct balance_priority or droop"
        )
    ordered = sorted(
        units, key=lambda u: (u.balance_priority is None, u.balance_priority or 0, u.name)
    )
    return ordered, "priority"


def _build(net: Network) -> Topology:
    problems: list[str] = []
    bus_names = sorted(net.buses)

    # Nodes: buses joined by closed ties.
    uf = _UnionFind(bus_names)
    closed = [t for t in net.ties.values() if t.closed]
    for t in closed:
        uf.union(t.bus_a, t.bus_b)
    node_of_bus = {b: uf.find(b) for b in bus_names}
    nodes: dict[str, list[str]] = {}
    for b in bus_names:
        nodes.setdefault(node_of_bus[b], []).append(b)

    roles = {u.name: role(u) for u in net.units.values()}

    # Islands: nodes joined by running passive two-ports (must form a tree).
    uf_isl = _UnionFind(sorted(nodes))
    passive_edges: list[tuple[Unit, str, str]] = []  # (unit, node a, node b)
    for u in net.units.values():
        if roles[u.name] != "passive":
            continue
        if len(u.ports) != 2:
            problems.append(f"passive unit '{u.name}' must have exactly two ports")
            continue
        pa, pb = (s.name for s in u.ports)
        na, nb = node_of_bus[u.port_buses[pa]], node_of_bus[u.port_buses[pb]]
        if not uf_isl.union(na, nb):
            problems.append(f"passive mesh through '{u.name}' (needs load flow, outside L1)")
            continue
        passive_edges.append((u, na, nb))
    island_nodes: dict[str, list[str]] = {}
    for n in sorted(nodes):
        island_nodes.setdefault(uf_isl.find(n), []).append(n)
    island_of_node = {n: uf_isl.find(n) for n in nodes}

    # Balancing units per island (keyed by island id until the root bus is known).
    bal_by_island: dict[str, list[Unit]] = {i: [] for i in island_nodes}
    energised: dict[str, bool] = {i: False for i in island_nodes}
    for u in net.units.values():
        r = roles[u.name]
        if r == "off":
            continue
        if r == "balancing":
            port = u.regulated_port()
            bal_by_island[island_of_node[node_of_bus[u.port_buses[port]]]].append(u)
        if r != "passive":
            for spec in u.ports:
                energised[island_of_node[node_of_bus[u.port_buses[spec.name]]]] = True

    islands: list[Island] = []
    island_name: dict[str, str] = {}
    for iid, inodes in island_nodes.items():
        buses = sorted(b for n in inodes for b in nodes[n])
        units, rule = _sharing_rule(buses[0], bal_by_island[iid], problems)
        root = units[0].port_buses[units[0].regulated_port()] if units else buses[0]
        island_name[iid] = root
        kinds = {net.buses[b].kind for b in buses}
        if len(kinds) != 1:
            problems.append(f"island '{root}' joins AC and DC buses")
        if energised[iid] and not units:
            problems.append(f"island '{root}' {buses} has running units but no balancing unit")
        islands.append(
            Island(
                name=root,
                kind=net.buses[root].kind,
                buses=tuple(buses),
                root_bus=root,
                balancing=tuple(units),
                rule=rule,
                tree=(),
                tree_nodes=(),
                energised=energised[iid],
            )
        )

    # Passive trees: BFS from the root node, edges stored leaf-first.
    adj: dict[str, list[tuple[Unit, str, str]]] = {n: [] for n in nodes}
    for u, na, nb in passive_edges:
        adj[na].append((u, na, nb))
        adj[nb].append((u, na, nb))
    node_root_bus: dict[str, str] = {}
    for isl, iid in zip(islands, island_nodes, strict=True):
        root_node = node_of_bus[isl.root_bus]
        node_root_bus[root_node] = isl.root_bus
        order: list[tuple[TreeEdge, str]] = []
        seen = {root_node}
        queue = deque([root_node])
        while queue:
            n = queue.popleft()
            for u, na, nb in adj[n]:
                child = nb if na == n else na
                if child in seen:
                    continue
                seen.add(child)
                pa, pb = (s.name for s in u.ports)
                child_port = pa if node_of_bus[u.port_buses[pa]] == child else pb
                parent_port = pb if child_port == pa else pa
                order.append((TreeEdge(u, child_port, parent_port), child))
                node_root_bus[child] = u.port_buses[child_port]
                queue.append(child)
        order.reverse()
        isl.tree = tuple(e for e, _ in order)
        isl.tree_nodes = tuple(tuple(nodes[c]) for _, c in order)

    # Tie spanning trees per node, leaf-first, rooted at the node root bus.
    tie_trees: dict[str, tuple[TieEdge, ...]] = {}
    tie_adj: dict[str, list[Tie]] = {b: [] for b in bus_names}
    for t in closed:
        tie_adj[t.bus_a].append(t)
        tie_adj[t.bus_b].append(t)
    for n, nbuses in nodes.items():
        root = node_root_bus.get(n, nbuses[0])
        edges: list[TieEdge] = []
        seen = {root}
        queue = deque([root])
        while queue:
            b = queue.popleft()
            for t in sorted(tie_adj[b], key=lambda x: x.name):
                child = t.bus_b if t.bus_a == b else t.bus_a
                if child in seen:
                    continue
                seen.add(child)
                edges.append(TieEdge(t, child, b))
                queue.append(child)
        edges.reverse()
        tie_trees[n] = tuple(edges)

    island_of_bus = {b: island_name[island_of_node[node_of_bus[b]]] for b in bus_names}
    downstream: dict[str, set[str]] = {isl.name: set() for isl in islands}
    for isl in islands:
        for u in isl.balancing:
            reg = u.regulated_port()
            for spec in u.ports:
                if spec.name == reg:
                    continue
                src = island_of_bus[u.port_buses[spec.name]]
                if src != isl.name:
                    downstream[src].add(isl.name)

    return Topology(
        key=net.state_key(),
        node_of_bus=node_of_bus,
        nodes={n: tuple(b) for n, b in nodes.items()},
        islands=islands,
        island_of_bus=island_of_bus,
        tie_trees=tie_trees,
        downstream=downstream,
        problems=problems,
    )
