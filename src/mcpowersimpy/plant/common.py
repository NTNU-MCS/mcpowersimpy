"""Shared building blocks of the v1 plant units.

``EtaTwoPortBase`` is the two-port of converters whose loss follows an efficiency curve
eta(x) evaluated at one port, the axis port A (x = |P_A| or |I_A|). With port powers positive
from the bus into the unit, the other port B is

    P_B = -eta(x) * P_A     if P_A >= 0  (power enters at A and leaves at B)
    P_B = -P_A / eta(x)     if P_A <  0  (power leaves at A and enters at B)

so that P_loss = P_A + P_B >= 0 for 0 < eta <= 1. With A = output port this is the v0.1
convention: P_in = P_out / eta(P_out) forward and P_in = eta(P_out) * P_out in reverse.
Given P_B, P_A is found by a bracketed root search (``solve_increasing``).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from mcpowersimpy.core.contract import (
    PortFlow,
    PortKind,
    StepContext,
    Unit,
    port_channels,
    port_metrics,
)
from mcpowersimpy.core.efficiency import EfficiencyModel
from mcpowersimpy.plant.efficiency_config import build_efficiency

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

    def channels(self) -> list[str]:
        return port_channels(self) + list(self.extra_channels)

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
        self._eff: EfficiencyModel = build_efficiency(spec, self.provenance, self.default_eta)

    def other_port(self, port: str) -> str:
        if port == self.in_port:
            return self.out_port
        if port == self.out_port:
            return self.in_port
        raise KeyError(f"{self.name}: no port '{port}'")

    def axis_operating_point(self, ctx: StepContext, p_axis_w: float) -> dict[str, float]:
        bus = self.bus_of(ctx, self.axis_port)
        p_abs = abs(p_axis_w)
        v = max(abs(bus.v_v), 1.0e-9)
        i = p_abs / v if bus.kind is PortKind.DC else p_abs / (math.sqrt(3.0) * v)
        return {
            "output_power_w": p_abs,
            "output_current_a": i,
            "output_voltage_v": v,
            "output_voltage_pu": bus.v_pu,
        }

    def eta_axis(self, ctx: StepContext, p_axis_w: float) -> float:
        """eta at axis-port power ``p_axis_w`` (W, either sign)."""
        op = self.axis_operating_point(ctx, p_axis_w)
        load_pu = self.bus_of(ctx, self.axis_port).p_to_pu(abs(p_axis_w))
        return float(self._eff.eta(load_pu, **op))

    def p_other_from_axis(self, ctx: StepContext, p_axis_w: float) -> float:
        eta = self.eta_axis(ctx, p_axis_w)
        return -eta * p_axis_w if p_axis_w >= 0.0 else -p_axis_w / eta

    def p_axis_from_other(self, ctx: StepContext, p_other_w: float) -> float:
        """Inverse of ``p_other_from_axis`` (decreasing map)."""
        if p_other_w == 0.0:
            return 0.0
        tol = 1.0e-9 * max(1.0, abs(p_other_w))
        # h(x) = -p_other_from_axis(x) is increasing in x.
        if p_other_w < 0.0:  # power leaves at the other port, enters at the axis port: x >= |P|
            return solve_increasing(
                lambda x: -self.p_other_from_axis(ctx, x), -p_other_w, -p_other_w,
                2.0 * -p_other_w, tol,
            )
        return solve_increasing(  # power enters at the other port: x in [-P, 0)
            lambda x: -self.p_other_from_axis(ctx, x), -p_other_w, -p_other_w, 0.0, tol
        )

    def q_at(self, ctx: StepContext, port: str, given: str, flow: PortFlow) -> float:
        """Reactive power at ``port`` when ``flow`` is given at port ``given`` (default 0)."""
        return 0.0

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        other = self.other_port(port)
        if port == self.axis_port:
            p_other = self.p_other_from_axis(ctx, flow.p_w)
        else:
            p_other = self.p_axis_from_other(ctx, flow.p_w)
        q_given = flow.q_var if self.port_spec(port).kind is PortKind.AC else 0.0
        return {
            port: PortFlow(flow.p_w, q_given),
            other: PortFlow(p_other, self.q_at(ctx, other, port, flow)),
        }
