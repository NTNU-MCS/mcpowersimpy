"""Mode-based network balance at L1 (ROADMAP Section 2.2; WP1 plan Section 3.3).

Unknowns. For every island I the net active power x_I that its balancing set must deliver,
and for AC islands the net reactive power y_I.

Evaluation for given (x, y):

1. Followers (``P``, ``I``): flow at the reference port = reference clipped to capability and
   scaled by the shedding or curtailment factor s_u in [0, 1]; ``transfer`` gives other ports.
2. Balancing sets deliver c_I = share(x_I) within their capability (rules ``single``,
   ``priority``, ``droop``); each unit's delivered power D_u gives the flow -D_u at its regulated
   port, ``transfer`` gives its other ports (which load other islands). Reactive power y_I is
   shared in proportion to |D_u| (equal shares if all D_u = 0) and is not limited at L1
   (bookkeeping; limit violations are flagged).
3. Passive tree flows follow leaf-to-root from the node balances.
4. Slack sigma_I = x_I - c_I is a virtual source at the island root bus: sigma_I > 0 is unserved
   power, sigma_I < 0 is curtailed surplus. Residual r_I = sum of all port powers in I - sigma_I,
   which equals N_I(x) - x_I with N_I the power of all other ports. It is smooth in x, and
   Newton converges also when a balancing set saturates.

Solution. Newton on r(x, y) = 0 with a finite-difference Jacobian, warm-started from the
previous step; the Jacobian is reused while the topology is unchanged and the step contracts.
Convergence: max_I |r_I| / S_base <= tol_pu.

Routing. While an island I has a deficit (surplus) beyond the limits of its balancing set, the
balancing units of other islands that draw power from I (feed power into I) are reduced first:
their delivery limits become f * D_u with one factor f in [0, 1], found by the Illinois method
on the excess of I. The other balancing units of their islands take over in priority order
(for example the storage path of an LVDC bus when the DC link from a saturated MVDC bus is
reduced). If even f = 0 leaves an excess in I, the feeders deliver nothing and the excess of I
is handled below.

Transfer clip. A follower with two or more ports on different islands is a transfer follower.
While I still has a deficit (surplus) after routing, the transfer followers whose ports in I
draw power from I (feed power into I) are reduced together by one factor f in [0, 1] (Illinois
method); the balancing set of their other island takes over. This is the quasi-static (L1)
equivalent of a converter's DC-link voltage limiter: a converter cannot draw from a bus that
nobody supplies, or push power into a bus that nobody absorbs. The reduction is booked as
clipped power (``clipped_unit_w``), not as shedding, curtailment or unserved power.

Saturation. While an island has a deficit (surplus), followers with ``shed_priority`` >= 1
(``curtail_priority`` >= 1) attached to the island or downstream of it are reduced, highest
priority first. A priority group shares one factor f in [0, 1], found by the Illinois method on
the island's excess x_I(f) - X_max (or X_min - x_I(f)). Remaining deficit is unserved, remaining
surplus is curtailed (D4.2 Sec. 2.2.1).

Stage order per island and direction: routing, transfer clip, priority groups, slack.

Islands without a balancing unit. Their slack is the exact sum of their port powers (zero when
no port carries power), not the Newton variable, so a dead island books no numerical residue.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from mcpowersimpy.core.contract import (
    PortCapability,
    PortFlow,
    PortKind,
    StepContext,
    Unit,
    check_port_flows,
)
from mcpowersimpy.core.network import Island, Network, Topology, role


@dataclass(frozen=True)
class SolverSettings:
    tol_pu: float = 1.0e-9
    max_iter: int = 30
    fd_rel_step: float = 1.0e-7
    slack_tol_pu: float = 1.0e-8
    max_shed_rounds: int = 20
    max_shed_iter: int = 40
    loss_tol_w: float = 1.0e-6


@dataclass(frozen=True)
class IslandResult:
    name: str
    demand_w: float
    delivered_w: float
    unserved_w: float
    curtailed_w: float
    q_demand_var: float
    q_unbalanced_var: float
    saturated: bool


@dataclass
class Solution:
    t_s: float
    flows: dict[str, dict[str, PortFlow]]
    islands: dict[str, IslandResult]
    tie_flows_w: dict[str, float]
    bus_residual_w: dict[str, float]
    bus_residual_pu: dict[str, float]
    shed_w: dict[str, float]
    curtailed_unit_w: dict[str, float]
    limiting: dict[str, bool]
    violations: dict[str, list[str]]
    loss_problems: list[str]
    iterations: int
    converged: bool
    # Reference reduction of transfer followers by the transfer clip (W, at the reference port).
    clipped_unit_w: dict[str, float] = field(default_factory=dict)

    @property
    def max_residual_pu(self) -> float:
        return max((abs(v) for v in self.bus_residual_pu.values()), default=0.0)

    @property
    def clipped_w(self) -> float:
        return math.fsum(self.clipped_unit_w.values())

    @property
    def unserved_w(self) -> float:
        return math.fsum(i.unserved_w for i in self.islands.values())

    @property
    def curtailed_w(self) -> float:
        return math.fsum(i.curtailed_w for i in self.islands.values())


# -- sharing rules ---------------------------------------------------------------------------


def _clip(x: float, lo: float, hi: float) -> float:
    return min(max(x, lo), hi)


def share_priority(x: float, lo: list[float], hi: list[float]) -> list[float]:
    """Units in order, each up to its limit, in both directions; start at clip(0)."""
    d = [_clip(0.0, a, b) for a, b in zip(lo, hi, strict=True)]
    rem = x - math.fsum(d)
    for i in range(len(d)):
        if rem > 0.0:
            inc = min(rem, hi[i] - d[i])
        elif rem < 0.0:
            inc = max(rem, lo[i] - d[i])
        else:
            break
        d[i] += inc
        rem -= inc
    return d


def share_droop(
    x: float, p0: list[float], k: list[float], lo: list[float], hi: list[float]
) -> list[float]:
    """Solve sum_i clip(p0_i + k_i * delta, lo_i, hi_i) = x for the common deviation delta."""
    n = len(k)
    if x >= math.fsum(hi):
        return list(hi)
    if x <= math.fsum(lo):
        return list(lo)
    bps = sorted(
        {(lim - p0[i]) / k[i] for i in range(n) for lim in (lo[i], hi[i]) if math.isfinite(lim)}
    )
    edges = [-math.inf, *bps, math.inf]
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        if math.isinf(a) and math.isinf(b):
            m = 0.0
        elif math.isinf(a):
            m = b - 1.0
        elif math.isinf(b):
            m = a + 1.0
        else:
            m = 0.5 * (a + b)
        fixed = 0.0
        p0_free = 0.0
        slope = 0.0
        for i in range(n):
            v = p0[i] + k[i] * m
            if v <= lo[i]:
                fixed += lo[i]
            elif v >= hi[i]:
                fixed += hi[i]
            else:
                p0_free += p0[i]
                slope += k[i]
        if slope == 0.0:
            continue
        delta = (x - fixed - p0_free) / slope
        if a - 1e-12 * max(1.0, abs(a)) <= delta <= b + 1e-12 * max(1.0, abs(b)):
            return [_clip(p0[i] + k[i] * delta, lo[i], hi[i]) for i in range(n)]
    raise RuntimeError("droop sharing found no solution")  # unreachable for lo <= hi


def share_mixed(
    x: float, p0: list[float], k: list[float], lo: list[float], hi: list[float], iso: list[bool]
) -> list[float]:
    """Droop set with isochronous units (PowerSysSim background note: isochronous load sharing).

    The isochronous units hold the reference (delta = 0), so the droop units deliver
    clip(p0_j) and the isochronous units share the residual by their own laws. When the
    isochronous units reach their limits, the deviation leaves the reference and the droop units
    take the rest along their droop lines. Continuous and non-decreasing in x.
    """
    ii = [i for i, f in enumerate(iso) if f]
    dd = [i for i, f in enumerate(iso) if not f]
    out = [0.0] * len(iso)
    fixed = [_clip(p0[i], lo[i], hi[i]) for i in dd]
    rem = x - math.fsum(fixed)
    iso_lo, iso_hi = math.fsum(lo[i] for i in ii), math.fsum(hi[i] for i in ii)
    if iso_lo <= rem <= iso_hi:
        part = share_droop(
            rem, [p0[i] for i in ii], [k[i] for i in ii], [lo[i] for i in ii], [hi[i] for i in ii]
        )
        for i, d in zip(ii, part, strict=True):
            out[i] = d
        for i, d in zip(dd, fixed, strict=True):
            out[i] = d
        return out
    lim = hi if rem > iso_hi else lo
    for i in ii:
        out[i] = lim[i]
    part = share_droop(
        x - math.fsum(lim[i] for i in ii),
        [p0[i] for i in dd],
        [k[i] for i in dd],
        [lo[i] for i in dd],
        [hi[i] for i in dd],
    )
    for i, d in zip(dd, part, strict=True):
        out[i] = d
    return out


# -- problem evaluation ----------------------------------------------------------------------


@dataclass
class _Eval:
    flows: dict[str, dict[str, PortFlow]]
    x: dict[str, float]
    c: dict[str, float]
    y: dict[str, float]
    q_slack: dict[str, float]
    d: dict[str, float]


class _Problem:
    def __init__(self, net: Network, topo: Topology, ctx: StepContext) -> None:
        self.net = net
        self.topo = topo
        self.ctx = ctx
        self.roles = {u.name: role(u) for u in net.units.values()}
        self.caps: dict[str, dict[str, PortCapability]] = {
            u.name: u.limited_capability(ctx)
            for u in net.units.values()
            if self.roles[u.name] != "off"
        }
        self.zero = {
            u.name: {s.name: PortFlow(0.0) for s in u.ports}
            for u in net.units.values()
            if self.roles[u.name] in ("off", "passive")
        }
        self.followers = [u for u in net.units.values() if self.roles[u.name] == "follower"]
        self.ref: dict[str, PortFlow] = {}
        self.ref_clipped: dict[str, bool] = {}
        for u in self.followers:
            port = u.ref_port()
            raw = u.reference(ctx)
            p = self.caps[u.name][port].clip_p(raw.p_w)
            self.ref[u.name] = PortFlow(p, raw.q_var)
            self.ref_clipped[u.name] = p != raw.p_w
        # Variables: (island, "p") for all islands, (island, "q") for AC islands.
        self.vars: list[tuple[str, str]] = []
        self.ip: dict[str, int] = {}
        self.iq: dict[str, int] = {}
        bases = []
        for isl in topo.islands:
            sb = net.buses[isl.root_bus].base.s_base_va
            self.ip[isl.name] = len(self.vars)
            self.vars.append((isl.name, "p"))
            bases.append(sb)
            if isl.kind is PortKind.AC:
                self.iq[isl.name] = len(self.vars)
                self.vars.append((isl.name, "q"))
                bases.append(sb)
        self.base = np.array(bases, dtype=float)
        # Delivery limits of the balancing units: D in [-p_max, -p_min] at the regulated port.
        self.lim: dict[str, tuple[float, float]] = {}
        for isl in topo.islands:
            for u in isl.balancing:
                cap = self.caps[u.name][u.regulated_port()]
                self.lim[u.name] = (-cap.p_max_w, -cap.p_min_w)

    def set_limits(self, isl: Island) -> tuple[float, float]:
        lo = math.fsum(self.lim[u.name][0] for u in isl.balancing)
        hi = math.fsum(self.lim[u.name][1] for u in isl.balancing)
        return lo, hi

    def follower_flows(self, scales: dict[str, float]) -> dict[str, dict[str, PortFlow]]:
        out = {}
        for u in self.followers:
            f = self.ref[u.name]
            s = scales.get(u.name, 1.0)
            out[u.name] = u.transfer(self.ctx, u.ref_port(), PortFlow(f.p_w * s, f.q_var * s))
        return out

    def share(self, isl: Island, x: float) -> list[float]:
        units = isl.balancing
        if not units:
            return []
        lo = [self.lim[u.name][0] for u in units]
        hi = [self.lim[u.name][1] for u in units]
        if isl.rule == "droop" and all(u.droop is not None for u in units):
            p0 = [u.droop.p0_w for u in units]  # type: ignore[union-attr]
            k = [u.droop.k_w for u in units]  # type: ignore[union-attr]
            iso = [u.isochronous for u in units]
            if any(iso) and not all(iso):
                return share_mixed(x, p0, k, lo, hi, iso)
            return share_droop(x, p0, k, lo, hi)
        return share_priority(x, lo, hi)

    def evaluate(
        self, z: np.ndarray, foll: dict[str, dict[str, PortFlow]]
    ) -> tuple[np.ndarray, _Eval]:
        ctx = self.ctx
        flows: dict[str, dict[str, PortFlow]] = {**self.zero, **foll}
        ev = _Eval(flows, {}, {}, {}, {}, {})
        for isl in self.topo.islands:
            x = float(z[self.ip[isl.name]])
            y = float(z[self.iq[isl.name]]) if isl.name in self.iq else 0.0
            ds = self.share(isl, x)
            ev.x[isl.name] = x
            ev.c[isl.name] = math.fsum(ds)
            ev.y[isl.name] = y
            ev.q_slack[isl.name] = 0.0 if ds else y
            total = math.fsum(abs(d) for d in ds)
            for u, d in zip(isl.balancing, ds, strict=True):
                w = abs(d) / total if total > 0.0 else 1.0 / len(ds)
                q = y * w if isl.kind is PortKind.AC else 0.0
                ev.d[u.name] = d
                flows[u.name] = u.transfer(ctx, u.regulated_port(), PortFlow(-d, -q))
        ports_at_bus = self.net.ports_at_bus
        for isl in self.topo.islands:
            ac = isl.kind is PortKind.AC
            for edge, node_buses in zip(isl.tree, isl.tree_nodes, strict=True):
                sp = 0.0
                sq = 0.0
                for b in node_buses:
                    for u, port in ports_at_bus[b]:
                        if u is edge.unit and port == edge.child_port:
                            continue
                        f = flows[u.name][port]
                        sp += f.p_w
                        sq += f.q_var
                child = PortFlow(-sp, -sq if ac else 0.0)
                flows[edge.unit.name] = edge.unit.transfer(ctx, edge.child_port, child)
        r = np.empty(len(self.vars))
        for isl in self.topo.islands:
            tp = 0.0
            tq = 0.0
            for b in isl.buses:
                for u, port in ports_at_bus[b]:
                    f = flows[u.name][port]
                    tp += f.p_w
                    tq += f.q_var
            r[self.ip[isl.name]] = tp - (ev.x[isl.name] - ev.c[isl.name])
            if isl.name in self.iq:
                r[self.iq[isl.name]] = tq - ev.q_slack[isl.name]
        return r, ev


# -- solver ----------------------------------------------------------------------------------


class BalanceSolver:
    """Solves the L1 network balance of a ``Network`` once per step."""

    def __init__(self, network: Network, settings: SolverSettings | None = None) -> None:
        self.net = network
        self.settings = settings if settings is not None else SolverSettings()
        self._z_prev: dict[tuple[str, str], float] = {}
        self._jac: tuple[tuple, np.ndarray] | None = None

    def solve(self, t_s: float, dt_s: float, ramp_free: bool = False) -> Solution:
        """Balance at t_s; ``ramp_free`` lifts the ramp limits (steady-state initialization)."""
        s = self.settings
        topo = self.net.topology()
        self.net.apply_bus_voltages(topo)
        ctx = StepContext(t_s, dt_s, self.net.buses, ramp_free)
        prob = _Problem(self.net, topo, ctx)
        z0 = np.array([self._z_prev.get(v, 0.0) for v in prob.vars], dtype=float)

        scales: dict[str, float] = {}
        z, ev, iters, conv = self._newton(prob, prob.follower_flows(scales), z0)
        total_iters = iters
        direction_of: dict[str, str] = {}
        clip_frac: dict[str, float] = {}
        exhausted: set[tuple[str, str]] = set()
        routed: set[tuple[str, str]] = set()
        clipped: set[tuple[str, str]] = set()
        for _ in range(s.max_shed_rounds):
            pick = self._worst_excess(prob, ev, exhausted)
            if pick is None:
                break
            isl, direction = pick
            if (isl.name, direction) not in routed:
                routed.add((isl.name, direction))
                feeders = self._feeders(prob, ev, isl, direction)
                if feeders:
                    z, ev, n_it, conv = self._reduce_feeders(
                        prob, isl, direction, feeders, ev, scales, z
                    )
                    total_iters += n_it
                    continue
            if (isl.name, direction) not in clipped:
                clipped.add((isl.name, direction))
                transfer = self._transfer_followers(prob, ev, isl, direction, scales)
                if transfer:
                    before = {u.name: scales.get(u.name, 1.0) for u in transfer}
                    scales, z, ev, n_it, conv = self._reduce_group(
                        prob, isl, direction, transfer, scales, z
                    )
                    total_iters += n_it
                    for name, s0 in before.items():
                        clip_frac[name] = clip_frac.get(name, 0.0) + s0 - scales.get(name, 1.0)
                    continue
            group = self._candidates(prob, isl, direction, scales)
            if not group:
                exhausted.add((isl.name, direction))
                continue
            for u in group:
                direction_of[u.name] = direction
            scales, z, ev, n_it, conv = self._reduce_group(prob, isl, direction, group, scales, z)
            total_iters += n_it

        for v, val in zip(prob.vars, z, strict=True):
            self._z_prev[v] = float(val)
        return self._finish(prob, ev, scales, direction_of, total_iters, conv, clip_frac)

    # -- Newton ------------------------------------------------------------------------------

    def _err(self, prob: _Problem, r: np.ndarray) -> float:
        return float(np.max(np.abs(r) / prob.base)) if r.size else 0.0

    def _fd_jacobian(self, prob: _Problem, foll: dict, z: np.ndarray, r: np.ndarray) -> np.ndarray:
        n = z.size
        jac = np.empty((n, n))
        for j in range(n):
            h = self.settings.fd_rel_step * max(abs(z[j]), prob.base[j])
            zj = z.copy()
            zj[j] += h
            rj, _ = prob.evaluate(zj, foll)
            jac[:, j] = (rj - r) / h
        return jac

    def _newton(
        self, prob: _Problem, foll: dict, z0: np.ndarray
    ) -> tuple[np.ndarray, _Eval, int, bool]:
        s = self.settings
        z = z0.copy()
        r, ev = prob.evaluate(z, foll)
        jac = None
        if self._jac is not None and self._jac[0] == prob.topo.key:
            if self._jac[1].shape == (z.size, z.size):
                jac = self._jac[1]
        fresh = False
        it = 0
        while True:
            err = self._err(prob, r)
            if err <= s.tol_pu:
                if jac is not None:
                    self._jac = (prob.topo.key, jac)
                return z, ev, it, True
            if it >= s.max_iter:
                return z, ev, it, False
            if jac is None:
                jac = self._fd_jacobian(prob, foll, z, r)
                fresh = True
            try:
                dz = np.linalg.solve(jac, -r)
            except np.linalg.LinAlgError:
                dz = np.linalg.lstsq(jac, -r, rcond=None)[0]
            z_new = z + dz
            r_new, ev_new = prob.evaluate(z_new, foll)
            it += 1
            if not fresh and self._err(prob, r_new) > 0.5 * err:
                jac = None  # stale Jacobian: rebuild and retry from z
                continue
            z, r, ev = z_new, r_new, ev_new
            fresh = False

    # -- shedding and curtailment ------------------------------------------------------------

    def _excess(self, prob: _Problem, ev: _Eval, isl: Island, direction: str) -> float:
        lo, hi = prob.set_limits(isl)
        x = ev.x[isl.name]
        return x - hi if direction == "shed" else lo - x

    def _worst_excess(
        self, prob: _Problem, ev: _Eval, exhausted: set[tuple[str, str]]
    ) -> tuple[Island, str] | None:
        best: tuple[float, Island, str] | None = None
        for isl in prob.topo.islands:
            base = prob.base[prob.ip[isl.name]]
            for direction in ("shed", "curtail"):
                if (isl.name, direction) in exhausted:
                    continue
                e = self._excess(prob, ev, isl, direction) / base
                if e > self.settings.slack_tol_pu and (best is None or e > best[0]):
                    best = (e, isl, direction)
        return None if best is None else (best[1], best[2])

    def _feeders(
        self, prob: _Problem, ev: _Eval, isl: Island, direction: str
    ) -> list[tuple[Unit, float]]:
        """Balancing units of other islands that draw from ``isl`` (deficit) or feed into it
        (surplus), with their present delivery D."""
        out: list[tuple[Unit, float]] = []
        buses = set(isl.buses)
        for other in prob.topo.islands:
            if other.name == isl.name:
                continue
            for u in other.balancing:
                reg = u.regulated_port()
                if not any(u.port_buses[p.name] in buses for p in u.ports if p.name != reg):
                    continue
                d = ev.d.get(u.name, 0.0)
                eps = 1.0e-9 * prob.base[prob.ip[other.name]]
                if (direction == "shed" and d > eps) or (direction == "curtail" and d < -eps):
                    out.append((u, d))
        return out

    def _reduce_feeders(
        self,
        prob: _Problem,
        isl: Island,
        direction: str,
        feeders: list[tuple[Unit, float]],
        ev: _Eval,
        scales: dict[str, float],
        z: np.ndarray,
    ) -> tuple[np.ndarray, _Eval, int, bool]:
        """Reduce the delivery of the feeders by one factor f in [0, 1] (Illinois method) until
        the excess of ``isl`` vanishes; their islands' other balancing units take over."""
        s = self.settings
        orig = {u.name: prob.lim[u.name] for u, _ in feeders}
        tol_w = 0.1 * s.slack_tol_pu * prob.base[prob.ip[isl.name]]
        foll = prob.follower_flows(scales)
        iters = 0

        def run(f: float) -> tuple[float, np.ndarray, _Eval, bool]:
            nonlocal iters
            for u, d0 in feeders:
                lo, hi = orig[u.name]
                if direction == "shed":
                    prob.lim[u.name] = (lo, max(lo, min(hi, f * d0)))
                else:
                    prob.lim[u.name] = (min(hi, max(lo, f * d0)), hi)
            zf, evf, it, conv = self._newton(prob, foll, z)
            iters += it
            return self._excess(prob, evf, isl, direction), zf, evf, conv

        e0, z0, ev0, conv0 = run(0.0)
        if e0 >= -tol_w:
            return z0, ev0, iters, conv0
        e1, z1, ev1, conv1 = run(1.0)
        a, ea, b, eb = 0.0, e0, 1.0, e1
        best = (z1, ev1, conv1)
        side = 0
        for _ in range(s.max_shed_iter):
            f = (a * eb - b * ea) / (eb - ea)
            ef, zf, evf, convf = run(f)
            best = (zf, evf, convf)
            if abs(ef) <= tol_w:
                break
            if ef > 0.0:
                b, eb = f, ef
                if side == -1:
                    ea *= 0.5
                side = -1
            else:
                a, ea = f, ef
                if side == 1:
                    eb *= 0.5
                side = 1
        return best[0], best[1], iters, best[2]

    def _transfer_followers(
        self,
        prob: _Problem,
        ev: _Eval,
        isl: Island,
        direction: str,
        scales: dict[str, float],
    ) -> list[Unit]:
        """Followers with ports in ``isl`` and on another island whose ports in ``isl`` draw
        power from it (deficit) or feed power into it (surplus)."""
        buses = set(isl.buses)
        eps = 1.0e-9 * prob.base[prob.ip[isl.name]]
        out: list[Unit] = []
        for u in prob.followers:
            if len(u.ports) < 2 or scales.get(u.name, 1.0) <= 0.0:
                continue
            inside = [p.name for p in u.ports if u.port_buses[p.name] in buses]
            if not inside or len(inside) == len(u.ports):
                continue
            p_in = math.fsum(ev.flows[u.name][p].p_w for p in inside)
            if (direction == "shed" and p_in > eps) or (direction == "curtail" and p_in < -eps):
                out.append(u)
        return out

    def _candidates(
        self, prob: _Problem, isl: Island, direction: str, scales: dict[str, float]
    ) -> list[Unit]:
        reach = prob.topo.downstream_closure(isl.name)
        cands: list[tuple[int, Unit]] = []
        for u in prob.followers:
            prio = u.shed_priority if direction == "shed" else u.curtail_priority
            p = prob.ref[u.name].p_w
            if prio <= 0 or scales.get(u.name, 1.0) <= 0.0:
                continue
            if (direction == "shed" and p <= 0.0) or (direction == "curtail" and p >= 0.0):
                continue
            if any(prob.topo.island_of_bus[b] in reach for b in u.port_buses.values()):
                cands.append((prio, u))
        if not cands:
            return []
        top = max(p for p, _ in cands)
        return [u for p, u in cands if p == top]

    def _reduce_group(
        self,
        prob: _Problem,
        isl: Island,
        direction: str,
        group: list[Unit],
        scales: dict[str, float],
        z: np.ndarray,
    ) -> tuple[dict[str, float], np.ndarray, _Eval, int, bool]:
        s = self.settings
        start = {u.name: scales.get(u.name, 1.0) for u in group}
        tol_w = 0.1 * s.slack_tol_pu * prob.base[prob.ip[isl.name]]
        iters = 0

        def run(f: float) -> tuple[float, dict, np.ndarray, _Eval, bool]:
            nonlocal iters
            sc = {**scales, **{n: v * f for n, v in start.items()}}
            zf, evf, it, conv = self._newton(prob, prob.follower_flows(sc), z)
            iters += it
            return self._excess(prob, evf, isl, direction), sc, zf, evf, conv

        e0, sc0, z0, ev0, conv0 = run(0.0)
        if e0 >= -tol_w:
            return sc0, z0, ev0, iters, conv0
        e1, sc1, z1, ev1, conv1 = run(1.0)
        a, ea, b, eb = 0.0, e0, 1.0, e1
        best = (sc1, z1, ev1, conv1)
        side = 0
        for _ in range(s.max_shed_iter):
            f = (a * eb - b * ea) / (eb - ea)
            ef, scf, zf, evf, convf = run(f)
            best = (scf, zf, evf, convf)
            if abs(ef) <= tol_w:
                break
            if ef > 0.0:
                b, eb = f, ef
                if side == -1:
                    ea *= 0.5
                side = -1
            else:
                a, ea = f, ef
                if side == 1:
                    eb *= 0.5
                side = 1
        return best[0], best[1], best[2], iters, best[3]

    # -- results -----------------------------------------------------------------------------

    def _finish(
        self,
        prob: _Problem,
        ev: _Eval,
        scales: dict[str, float],
        direction_of: dict[str, str],
        iterations: int,
        converged: bool,
        clip_frac: dict[str, float] | None = None,
    ) -> Solution:
        net, topo = self.net, prob.topo
        flows = ev.flows
        clip_frac = clip_frac or {}
        port_sum = {
            b: math.fsum(flows[u.name][p].p_w for u, p in net.ports_at_bus[b]) for b in net.buses
        }
        # Tie flows: carry each bus sum towards the node root bus along the tie tree.
        tie_flows = {t: 0.0 for t in net.ties}
        carried = dict(port_sum)
        for edges in topo.tie_trees.values():
            for e in edges:
                p = carried[e.child_bus]
                tie_flows[e.tie.name] = p if e.tie.bus_a == e.parent_bus else -p
                carried[e.parent_bus] += p
        islands: dict[str, IslandResult] = {}
        slack_at_bus = {b: 0.0 for b in net.buses}
        for isl in topo.islands:
            x, c = ev.x[isl.name], ev.c[isl.name]
            sigma = x - c
            if not isl.balancing:
                # No balancing unit: the slack is the exact net demand of the island's ports
                # (zero for a dead island), not the Newton variable with its residue.
                x = sigma = math.fsum(port_sum[b] for b in isl.buses)
            slack_at_bus[isl.root_bus] = sigma
            tol = self.settings.slack_tol_pu * prob.base[prob.ip[isl.name]]
            islands[isl.name] = IslandResult(
                name=isl.name,
                demand_w=x,
                delivered_w=c,
                unserved_w=max(sigma, 0.0),
                curtailed_w=max(-sigma, 0.0),
                q_demand_var=ev.y[isl.name],
                q_unbalanced_var=ev.q_slack[isl.name],
                saturated=abs(sigma) > tol,
            )
        residual_w = {}
        residual_pu = {}
        for b in net.buses:
            draw = 0.0
            for t in net.ties.values():
                if t.bus_a == b:
                    draw += tie_flows[t.name]
                elif t.bus_b == b:
                    draw -= tie_flows[t.name]
            res = port_sum[b] + draw - slack_at_bus[b]
            residual_w[b] = res
            residual_pu[b] = net.buses[b].p_to_pu(res)

        shed_w: dict[str, float] = {}
        curtailed_unit_w: dict[str, float] = {}
        clipped_unit_w: dict[str, float] = {}
        limiting: dict[str, bool] = {}
        violations: dict[str, list[str]] = {}
        loss_problems: list[str] = []
        for u in net.units.values():
            uf = flows[u.name]
            loss_problems += check_port_flows(u, uf, self.settings.loss_tol_w, prob.ctx)
            r = prob.roles[u.name]
            lim = False
            if r == "follower":
                ref = abs(prob.ref[u.name].p_w)
                cf = clip_frac.get(u.name, 0.0)
                clipped = cf * ref
                if u.name in clip_frac:
                    clipped_unit_w[u.name] = clipped
                reduced = max(0.0, 1.0 - scales.get(u.name, 1.0) - cf) * ref
                if direction_of.get(u.name) == "shed":
                    shed_w[u.name] = reduced
                elif direction_of.get(u.name) == "curtail":
                    curtailed_unit_w[u.name] = reduced
                lim = prob.ref_clipped[u.name] or reduced > 0.0 or clipped > 0.0
            elif r == "balancing":
                lo, hi = prob.lim[u.name]
                d = ev.d[u.name]
                x = ev.x[topo.island_of_bus[u.port_buses[u.regulated_port()]]]
                eps = 1e-9 * max(1.0, abs(d))
                lim = (x > 0.0 and math.isfinite(hi) and d >= hi - eps) or (
                    x < 0.0 and math.isfinite(lo) and d <= lo + eps
                )
            if r != "off":
                found: list[str] = []
                for port, cap in prob.caps[u.name].items():
                    bus = net.buses[u.port_buses[port]]
                    found += [f"{port}: {m}" for m in cap.violations(uf[port], bus)]
                if found:
                    violations[u.name] = found
                    lim = True
            limiting[u.name] = lim
        return Solution(
            t_s=prob.ctx.t_s,
            flows=flows,
            islands=islands,
            tie_flows_w=tie_flows,
            bus_residual_w=residual_w,
            bus_residual_pu=residual_pu,
            shed_w=shed_w,
            curtailed_unit_w=curtailed_unit_w,
            limiting=limiting,
            violations=violations,
            loss_problems=loss_problems,
            iterations=iterations,
            converged=converged,
            clipped_unit_w=clipped_unit_w,
        )
