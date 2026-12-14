"""Shared building blocks of the v1 plant units.

``EtaTwoPortBase`` is the two-port of converters whose loss follows an efficiency curve
eta(x) evaluated at one port, the axis port A (x = |P_A| or |I_A|). With port powers positive
from the bus into the unit, the other port B is

    P_B = -eta(x) * P_A     if P_A >= 0  (power enters at A and leaves at B)
    P_B = -P_A / eta(x)     if P_A <  0  (power leaves at A and enters at B)

so that P_loss = P_A + P_B >= 0 for 0 < eta <= 1. With A = output port this is the reference model
convention: P_in = P_out / eta(P_out) forward and P_in = eta(P_out) * P_out in reverse.
Loss models (``EfficiencyModel.is_loss_model``, D4.2 quadratic loss fits) give the loss at the
axis-port quantity x directly, in both directions:

    P_B = -P_A + P_loss(x),   P_loss(0) = a0 (standby loss, drawn at zero transfer)

Given P_B, P_A is found by a bracketed root search (``solve_increasing``); P_A - P_loss(P_A) is
increasing for every physical loss model (dP_loss/dP < 1).

Further helpers: ``first_order_lag`` (exact discretisation of a closed-loop first-order lag,
deviation No. 2), ``OverloadBudget`` (time-limited overload), window mapping between the ports of
a two-port (``EtaTwoPortBase.map_window``).

Regulated port other than the output port (WP4; for example a DAB holding MVDC, or an AFE
forming its AC bus): the two-port units state their active-power window at ``out_port``. When a
balancing unit regulates the other port, ``limited_capability`` maps that window through the
loss model to the regulated port, so the balance solver limits the delivery there.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

from mcpowersimpy.core.contract import (
    BALANCING_MODES,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    StepContext,
    Unit,
    port_channels,
    port_metrics,
)
from mcpowersimpy.core.efficiency import DirectionalEfficiency, EfficiencyModel
from mcpowersimpy.plant.efficiency_config import build_efficiency, voltage_ports

INF = math.inf


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def ramp_span(rate_per_s: float, dt_s: float) -> float:
    """Change reachable within ``dt_s`` at a ramp rate (rate < 0 as 0; infinite if dt_s is)."""
    if math.isinf(dt_s):
        return math.inf
    return max(0.0, rate_per_s) * dt_s


def ramp_window(prev: float, rate_per_s: float, dt_s: float) -> tuple[float, float]:
    """Values reachable from ``prev`` within one step at a ramp rate (rate < 0 treated as 0)."""
    d = ramp_span(rate_per_s, dt_s)
    return prev - d, prev + d


def first_order_lag(prev: float, target: float, tau_s: float, dt_s: float) -> float:
    """Exact discretisation of tau dx/dt = target - x over one step with the target held:

        x[k+1] = target + (x[k] - target) exp(-dt / tau)

    ``tau_s <= 0`` or an infinite ``dt_s`` (ramp-free step) returns the target.
    """
    if tau_s <= 0.0 or math.isinf(dt_s):
        return target
    return target + (prev - target) * math.exp(-dt_s / tau_s)


@dataclass
class OverloadBudget:
    """Time-limited overload: up to ``factor`` times rating for ``t_on_s`` within every
    ``t_period_s`` (for example 1.5 for 60 s per 600 s).

    State: remaining overload time b in [0, t_on_s]. Per step of length dt with load ratio
    r = |load| / rating:

        b <- max(0, b - dt)                                         if r > 1
        b <- min(t_on_s, b + dt t_on_s / (t_period_s - t_on_s))     if r <= 1

    so a full budget used at once is restored after t_period_s - t_on_s at or below rating. The
    admissible ratio for the next step is ``factor`` while b > 0 and the budget is not locked,
    else 1. An exhausted budget (b = 0) locks the overload until b is restored to t_on_s, so
    "factor for t_on_s per t_period_s" holds also when the load stays at the limit (without
    the lock, each step of recovery would re-enable a short overload). Resolution: one step.
    """

    factor: float
    t_on_s: float
    t_period_s: float
    budget_s: float = math.nan
    locked: bool = False

    def __post_init__(self) -> None:
        if not (self.factor >= 1.0 and self.t_on_s > 0.0 and self.t_period_s > self.t_on_s):
            raise ValueError("overload needs factor >= 1 and 0 < t_on_s < t_period_s")
        if math.isnan(self.budget_s):
            self.budget_s = self.t_on_s

    def ratio(self) -> float:
        """Admissible load ratio (multiple of rating) for the next step."""
        return self.factor if self.budget_s > 0.0 and not self.locked else 1.0

    def update(self, load_ratio: float, dt_s: float) -> None:
        if load_ratio > 1.0 + 1.0e-9:
            self.budget_s = max(0.0, self.budget_s - dt_s)
            if self.budget_s <= 0.0:
                self.locked = True
        else:
            rate = self.t_on_s / (self.t_period_s - self.t_on_s)
            self.budget_s = min(self.t_on_s, self.budget_s + dt_s * rate)
            if self.budget_s >= self.t_on_s - 1.0e-9:
                self.locked = False


def solve_increasing(
    f: Callable[[float], float],
    target: float,
    lo: float,
    hi: float,
    tol: float,
    max_iter: int = 200,
) -> float:
    """Solve f(x) = target for f non-decreasing on [lo, hi] (Illinois method).

    The bracket is widened geometrically (up to 60 times) if f(lo) > target or f(hi) < target.
    Returns the bracket end when the target is outside the reachable range.
    """
    flo, fhi = f(lo) - target, f(hi) - target
    width = max(hi - lo, 1.0)
    for _ in range(60):
        if flo <= 0.0:
            break
        lo -= width
        width *= 2.0
        flo = f(lo) - target
    width = max(hi - lo, 1.0)
    for _ in range(60):
        if fhi >= 0.0:
            break
        hi += width
        width *= 2.0
        fhi = f(hi) - target
    if flo > 0.0:
        return lo
    if fhi < 0.0:
        return hi
    if flo == 0.0:
        return lo
    if fhi == 0.0:
        return hi
    side = 0
    x = lo
    for _ in range(max_iter):
        x = (lo * fhi - hi * flo) / (fhi - flo)
        fx = f(x) - target
        if abs(fx) <= tol or hi - lo <= 1e-15 * max(1.0, abs(x)):
            return x
        if fx > 0.0:
            hi, fhi = x, fx
            if side == -1:
                flo *= 0.5
            side = -1
        else:
            lo, flo = x, fx
            if side == 1:
                fhi *= 0.5
            side = 1
    return x


class PlantUnit(Unit):
    """Unit with the standard port channels plus unit-specific channels."""

    extra_channels: ClassVar[tuple[str, ...]] = ()
    # Port whose bus S_base is the per-unit base of p_min_pu, p_max_pu and ramp_p_pu_per_s.
    rating_port: ClassVar[str | None] = None

    def channels(self) -> list[str]:
        return port_channels(self) + list(self.extra_channels)

    def ratings(self, buses: Mapping[str, Any]) -> dict[str, float | str]:
        """Power window and ramp in W from the per-unit parameters on the S_base of the bus of
        ``rating_port`` (limits at or above 1e11 are treated as absent)."""
        cfg = getattr(self, "cfg", None)
        port = self.rating_port
        if cfg is None or port is None or port not in self.port_buses:
            return {}
        s = buses[self.port_buses[port]].base.s_base_va
        out: dict[str, float | str] = {"rating_port": port, "s_base_va": s}
        for key in ("p_min_pu", "p_max_pu"):
            v = getattr(cfg, key, None)
            if isinstance(v, (int, float)):
                out[key[:-3] + "_w"] = float(v) * s
        r = getattr(cfg, "ramp_p_pu_per_s", None)
        if isinstance(r, (int, float)) and r < 1.0e11:
            out["ramp_w_per_s"] = float(r) * s
        return out

    def finish_metrics(
        self,
        ctx: StepContext,
        flows: Mapping[str, PortFlow],
        extra: Mapping[str, float],
        port_values: Mapping[str, float] | None = None,
    ) -> dict[str, float]:
        """Port metrics plus ``extra``; checks that the names match the declared channels.

        Units whose P_int depends on their state pass ``port_values`` computed before the
        state update (``port_metrics``), so P_int and P_loss refer to the start of the step.
        """
        out = dict(port_values) if port_values is not None else port_metrics(self, flows, ctx)
        missing = set(self.extra_channels) - set(extra)
        unknown = set(extra) - set(self.extra_channels)
        if missing or unknown:
            raise RuntimeError(f"{self.name}: channel mismatch {sorted(missing | unknown)}")
        out.update({k: float(extra[k]) for k in self.extra_channels})
        return out

    def bus_of(self, ctx: StepContext, port: str):
        return ctx.buses[self.port_buses[port]]


class IdealConsumer(PlantUnit):
    """Consumer that turns all consumed electrical power into useful power.

    P_int = -P_useful = -(sum of port powers), so P_loss = 0. Loads with a drive or other
    conversion model are planned to set P_useful = eta * P (loss = drive loss, WP2).
    """

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        return -math.fsum(f.p_w for f in flows.values())


class DriveConsumer(IdealConsumer):
    """Consumer with an optional drive (D4.2 Sec. 4.7.1, propulsion electric load).

    With the consumed electrical power P_cons = sum of port powers and the drive chain
    (``plant/drive_chain.py``; one stage on the input basis is the WP2 drive with eta_drv(x) at
    x = P_cons / P_rating, P_rating = ``drive_rating_w`` or the bus S_base):

        P_useful = P_shaft(P_cons),  P_loss,drv = P_cons - P_shaft,  P_int = -P_useful

    so the unit loss is the drive loss. Without a drive model P_shaft = P_cons (ideal load).
    A load that knows its shaft demand of the step (``set_shaft_demand``) reports that value as
    P_shaft when its electrical demand is served in full (no round trip through the chain).
    """

    drive_rating_w: float | None = None

    def setup_drive(
        self, spec: Any, rating_w: float | None, chain: list[Any] | None = None
    ) -> None:
        from mcpowersimpy.plant.drive_chain import DriveChain, DriveStage

        if spec is not None and chain:
            raise ValueError(f"unit '{self.name}': give drive_efficiency or drive_chain, not both")
        stages: list[DriveStage] = []
        if spec is not None:
            stages.append(DriveStage(build_efficiency(spec, self.provenance, 1.0), "input"))
        for i, st in enumerate(chain or []):
            stages.append(
                DriveStage(
                    build_efficiency(st.efficiency, self.provenance, 1.0),
                    st.basis,
                    st.rating_w,
                    st.label or f"stage{i}",
                )
            )
        self._drive: DriveChain | None = DriveChain(stages) if stages else None
        self.drive_rating_w = rating_w
        self._shaft_demand: tuple[float, float] | None = None

    @property
    def has_drive(self) -> bool:
        return getattr(self, "_drive", None) is not None

    def bind_run(self, dt_s: float, steps: int, buses: Mapping[str, Any] | None = None) -> None:
        if buses is not None and self.ports[0].name in self.port_buses:
            self._bus_s_base = float(buses[self.port_buses[self.ports[0].name]].base.s_base_va)

    def _drive_ratings(self, ctx: StepContext | None) -> list[float]:
        out = []
        for st in self._drive.stages:  # type: ignore[union-attr]
            r = st.rating_w if st.rating_w is not None else self.drive_rating_w
            if r is None:
                if ctx is not None:
                    r = self.bus_of(ctx, self.ports[0].name).base.s_base_va
                elif getattr(self, "_bus_s_base", None) is not None:
                    r = self._bus_s_base
                elif not st.needs_rating:
                    r = 1.0
                else:
                    raise ValueError(f"unit '{self.name}': drive efficiency needs the step context")
            out.append(float(r))
        return out

    def set_shaft_demand(self, p_e_w: float | None, p_shaft_w: float | None) -> None:
        """Electrical and shaft demand of the present step (None: no shaft demand)."""
        self._shaft_demand = None if p_e_w is None or p_shaft_w is None else (p_e_w, p_shaft_w)

    def drive_shaft(self, p_cons_w: float, ctx: StepContext | None) -> tuple[float, float, float]:
        """(P_shaft, eta_drive, P_loss_drive) of consumed power P_cons."""
        if not self.has_drive:
            return p_cons_w, 1.0, 0.0
        sd = getattr(self, "_shaft_demand", None)
        if sd is not None and p_cons_w == sd[0] and p_cons_w > 0.0:
            p_sh = sd[1]
            return p_sh, p_sh / p_cons_w, p_cons_w - p_sh
        return self._drive.shaft(p_cons_w, self._drive_ratings(ctx))  # type: ignore[union-attr]

    def drive_electrical(self, p_shaft_w: float, ctx: StepContext | None) -> float:
        """Electrical power that delivers shaft power P_shaft (inverse chain)."""
        if not self.has_drive:
            return max(0.0, p_shaft_w)
        return self._drive.electrical(p_shaft_w, self._drive_ratings(ctx))  # type: ignore[union-attr]

    def drive_eta(self, p_cons_w: float, ctx: StepContext | None) -> float:
        if not self.has_drive or p_cons_w <= 0.0:
            return 1.0
        return self.drive_shaft(p_cons_w, ctx)[1]

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        p = math.fsum(f.p_w for f in flows.values())
        if not self.has_drive:
            return -p
        if self._drive.legacy and getattr(self, "_shaft_demand", None) is None:  # type: ignore[union-attr]
            return -self.drive_eta(p, ctx) * p
        return -self.drive_shaft(p, ctx)[0]

    def drive_metrics(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], demand_w: float
    ) -> dict[str, float]:
        """``P_unserved_W`` and, with a drive, ``eta_drive``, ``P_shaft_W``, ``P_loss_drive_W``.

        A load in RUN in an active mode keeps its demand (also on a dead bus: the blackout of
        WP4); a load switched off (mode ``off`` or ``standby``) or not running has no demand, so
        its unserved power is 0 (WP5; before, a switched-off load reported its full demand)."""
        p = math.fsum(f.p_w for f in flows.values())
        on = self.is_running and self.mode not in (Mode.OFF, Mode.STANDBY)
        out = {"P_unserved_W": max(0.0, demand_w - p) if on else 0.0}
        if self.has_drive:
            p_sh, eta, loss = self.drive_shaft(p, ctx)
            out.update({"eta_drive": eta, "P_shaft_W": p_sh, "P_loss_drive_W": loss})
        return out

    def drive_channels(self) -> tuple[str, ...]:
        return ("P_unserved_W",) + (
            ("eta_drive", "P_shaft_W", "P_loss_drive_W") if self.has_drive else ()
        )


class EtaTwoPortBase(PlantUnit):
    """Two-port with an efficiency curve evaluated at the axis port (see module docstring)."""

    in_port: ClassVar[str]
    out_port: ClassVar[str]
    default_eta: ClassVar[float] = 0.98

    def setup_efficiency(
        self, spec: Any, axis_port: str | None = None, axis_quantity: str = "power"
    ) -> None:
        self.axis_port = axis_port or self.out_port
        self.axis_quantity = axis_quantity
        port_names = {p.name for p in self.ports}
        for vp in voltage_ports(spec):
            if vp not in port_names:
                raise ValueError(
                    f"unit '{self.name}': efficiency voltage_port '{vp}' is not a "
                    f"port {sorted(port_names)}"
                )
        if axis_port is not None and axis_port not in port_names:
            raise ValueError(f"unit '{self.name}': efficiency axis port '{axis_port}' unknown")
        self._eff: EfficiencyModel = build_efficiency(spec, self.provenance, self.default_eta)
        # Reference-model path: an efficiency curve without direction at the output port. Capability
        # estimates keep the reference-model fixed-point iterations on eta_axis in this case.
        self._legacy_eta = (
            not self._eff.is_loss_model
            and not isinstance(self._eff, DirectionalEfficiency)
            and self.axis_port == self.out_port
        )

    def attach(self, buses: Mapping[str, Any]) -> None:
        super().attach(buses)
        port = getattr(self, "axis_port", None)
        if port is not None and port in self.port_buses:  # base of pu curves without rating_w
            self._axis_s_base = float(buses[self.port_buses[port]].base.s_base_va)

    @property
    def standby_loss_w(self) -> float:
        """Loss drawn at zero transfer in RUN (a0 of a loss model, 0 for efficiency curves)."""
        return 0.0 if not self._eff.is_loss_model else self._loss_at(None, 0.0)

    def other_port(self, port: str) -> str:
        if port == self.in_port:
            return self.out_port
        if port == self.out_port:
            return self.in_port
        raise KeyError(f"{self.name}: no port '{port}'")

    def is_forward(self, p_axis_w: float) -> bool:
        """True if axis-port power ``p_axis_w`` means flow from in_port to out_port."""
        if self.axis_port == self.in_port:
            return p_axis_w >= 0.0
        return p_axis_w <= 0.0

    def axis_operating_point(self, ctx: StepContext, p_axis_w: float) -> dict[str, Any]:
        bus = self.bus_of(ctx, self.axis_port)
        p_abs = abs(p_axis_w)
        v = max(abs(bus.v_v), 1.0e-9)
        i = p_abs / v if bus.kind is PortKind.DC else p_abs / (math.sqrt(3.0) * v)
        return {
            "axis_s_base_va": bus.base.s_base_va,
            "output_power_w": p_abs,
            "output_current_a": i,
            "output_voltage_v": v,
            "output_voltage_pu": bus.v_pu,
            "forward": self.is_forward(p_axis_w),
            "port_voltage_v": {p.name: self.bus_of(ctx, p.name).v_v for p in self.ports},
        }

    def eta_axis(self, ctx: StepContext, p_axis_w: float) -> float:
        """eta at axis-port power ``p_axis_w`` (W, either sign)."""
        op = self.axis_operating_point(ctx, p_axis_w)
        load_pu = self.bus_of(ctx, self.axis_port).p_to_pu(abs(p_axis_w))
        return float(self._eff.eta(load_pu, **op))

    def _loss_at(self, ctx: StepContext | None, p_axis_w: float) -> float:
        if ctx is None:  # standby loss of a loss model: no bus-dependent quantity at zero
            op: dict[str, Any] = {
                "axis_s_base_va": getattr(self, "_axis_s_base", None),
                "output_power_w": 0.0,
                "output_current_a": 0.0,
                "forward": True,
            }
            return float(self._eff.loss_w(0.0, 0.0, **op))
        op = self.axis_operating_point(ctx, p_axis_w)
        load_pu = self.bus_of(ctx, self.axis_port).p_to_pu(abs(p_axis_w))
        return float(self._eff.loss_w(p_axis_w, load_pu, **op))

    def p_other_from_axis(self, ctx: StepContext, p_axis_w: float) -> float:
        if self._eff.is_loss_model:
            return -p_axis_w + self._loss_at(ctx, p_axis_w)
        eta = self.eta_axis(ctx, p_axis_w)
        return -eta * p_axis_w if p_axis_w >= 0.0 else -p_axis_w / eta

    def p_axis_from_other(self, ctx: StepContext, p_other_w: float) -> float:
        """Inverse of ``p_other_from_axis`` (decreasing map)."""
        if p_other_w == 0.0 and not self._eff.is_loss_model:
            return 0.0
        tol = 1.0e-9 * max(1.0, abs(p_other_w))
        if self._eff.is_loss_model:
            span = max(abs(p_other_w), 1.0)
            return solve_increasing(
                lambda x: -self.p_other_from_axis(ctx, x), -p_other_w, -span, span, tol
            )
        # h(x) = -p_other_from_axis(x) is increasing in x.
        if p_other_w < 0.0:  # power leaves at the other port, enters at the axis port: x >= |P|
            return solve_increasing(
                lambda x: -self.p_other_from_axis(ctx, x),
                -p_other_w,
                -p_other_w,
                2.0 * -p_other_w,
                tol,
            )
        return solve_increasing(  # power enters at the other port: x in [-P, 0)
            lambda x: -self.p_other_from_axis(ctx, x), -p_other_w, -p_other_w, 0.0, tol
        )

    def p_other(self, ctx: StepContext, port: str, p_w: float) -> float:
        """Active power at the other port when ``p_w`` is given at ``port``."""
        if port == self.axis_port:
            return self.p_other_from_axis(ctx, p_w)
        return self.p_axis_from_other(ctx, p_w)

    def map_window(self, ctx: StepContext, port: str, lo: float, hi: float) -> tuple[float, float]:
        """Map an active-power window at ``port`` to the other port (the map is decreasing)."""
        f = [self.p_other(ctx, port, x) if math.isfinite(x) else -x for x in (hi, lo)]
        return f[0], f[1]

    def limited_capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        """Capability with commanded limits; a balancing unit that regulates the port opposite
        to ``out_port`` gets the ``out_port`` window mapped to its regulated port (where that
        port has no window of its own)."""
        caps = super().limited_capability(ctx)
        if self.mode not in BALANCING_MODES:
            return caps
        reg = self.regulated_port()
        win = self.out_port
        if reg == win:
            return caps
        c_reg = caps[reg]
        if math.isfinite(c_reg.p_min_w) or math.isfinite(c_reg.p_max_w):
            return caps
        lo, hi = self.map_window(ctx, win, caps[win].p_min_w, caps[win].p_max_w)
        caps[reg] = dataclasses.replace(c_reg, p_min_w=lo, p_max_w=hi)
        return caps

    def eta_dir(self, ctx: StepContext, p_out_mag_w: float, forward: bool = True) -> float:
        """Effective efficiency output / input when the output power is ``p_out_mag_w``.

        The output is out_port for forward flow and in_port for reverse flow. With a reference-model curve
        (no direction, axis at the output port) this is eta_axis at that magnitude, as in the reference model.
        """
        if self._legacy_eta:
            return self.eta_axis(ctx, p_out_mag_w)
        if p_out_mag_w <= 0.0:
            return 1.0
        out = self.out_port if forward else self.in_port
        p_in = self.p_other(ctx, out, -p_out_mag_w)
        return p_out_mag_w / p_in if p_in > p_out_mag_w else 1.0

    def q_at(self, ctx: StepContext, port: str, given: str, flow: PortFlow) -> float:
        """Reactive power at ``port`` when ``flow`` is given at port ``given`` (default 0)."""
        return 0.0

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        other = self.other_port(port)
        p_other = self.p_other(ctx, port, flow.p_w)
        q_given = flow.q_var if self.port_spec(port).kind is PortKind.AC else 0.0
        return {
            port: PortFlow(flow.p_w, q_given),
            other: PortFlow(p_other, self.q_at(ctx, other, port, flow)),
        }
