"""Ideal units on the v1 contract for unit and network tests (imported as ``ideal_units``).

IdealLoad:       reference P = p_w >= 0 at port ``dc`` (consumes); capability [0, p_max_w].
                 All consumed power is useful: P_int = -P_dc, P_loss = 0.
IdealAcLoad:     reference P = p_w, Q = q_var at port ``ac``; limits s_max_va, i_max_a; P_loss = 0.
IdealSource:     port ``dc``. Mode P: reference -p_w. Balancing (Vdc, droop): delivers up to
                 p_max_w and absorbs up to p_absorb_max_w; capability [-p_max_w, p_absorb_max_w].
                 Lossless internal source: P_int = -P_dc, so P_loss = 0.
IdealAcSource:   as IdealSource on an AC port ``ac`` (modes P, Vf, droop).
EtaTwoPort:      constant efficiency eta in both directions between ports ``a`` and ``b``:
                 power entering at one port (P >= 0) leaves at the other as -eta * P;
                 power leaving at one port (P < 0) needs -P / eta at the other.
                 Loss = P_a + P_b >= 0. Modes P (reference at ``b``), Vdc (regulates ``b``),
                 passive. Reactive power passes unchanged between two AC ports.
QuadTwoPort:     loss = a0_w + c_per_w * P_b^2 with P_b the power at port ``b``; given P_a,
                 P_b is the root of c P_b^2 - P_b + (a0 - P_a) = 0 with the smaller magnitude.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
    Unit,
    port_channels,
    port_metrics,
)
from mcpowersimpy.core.registry import UnitRegistry


class _Ideal(Unit):
    def channels(self) -> list[str]:
        return port_channels(self)

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        return port_metrics(self, flows, ctx)

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {port: flow}


class _IdealConsumer(_Ideal):
    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        # Useful power leaves the electrical domain: P_int = -P_useful.
        return -math.fsum(f.p_w for f in flows.values())


class IdealLoad(_IdealConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("dc", PortKind.DC),)
    modes = frozenset({Mode.P, Mode.OFF})
    default_mode = Mode.P

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {"dc": PortCapability(0.0, float(self.params.get("p_max_w", math.inf)))}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(float(self.params.get("p_w", 0.0)))


class IdealAcLoad(_IdealConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("ac", PortKind.AC),)
    modes = frozenset({Mode.P})
    default_mode = Mode.P

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {
            "ac": PortCapability(
                0.0,
                float(self.params.get("p_max_w", math.inf)),
                -math.inf,
                math.inf,
                s_max_va=float(self.params.get("s_max_va", math.inf)),
                i_max_a=float(self.params.get("i_max_a", math.inf)),
            )
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(float(self.params.get("p_w", 0.0)), float(self.params.get("q_var", 0.0)))


class IdealSource(_Ideal):
    category = Category.PRODUCER
    ports = (PortSpec("dc", PortKind.DC),)
    modes = frozenset({Mode.P, Mode.VDC, Mode.DROOP, Mode.OFF})
    default_mode = Mode.P

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        p_max = float(self.params.get("p_max_w", math.inf))
        p_abs = float(self.params.get("p_absorb_max_w", 0.0))
        port = self.ports[0].name
        return {port: PortCapability(-p_max, p_abs, -math.inf, math.inf)}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(-float(self.params.get("p_w", 0.0)))

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        # Lossless: the internal source releases exactly what the port delivers.
        return -math.fsum(f.p_w for f in flows.values())


class IdealAcSource(IdealSource):
    ports = (PortSpec("ac", PortKind.AC),)
    modes = frozenset({Mode.P, Mode.VF, Mode.DROOP})
    default_mode = Mode.VF


class EtaTwoPort(_Ideal):
    category = Category.CONVERTER
    ports = (PortSpec("a", PortKind.DC), PortSpec("b", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.VF, Mode.PASSIVE})
    default_mode = Mode.P
    balancing_port = "b"

    @property
    def eta(self) -> float:
        return float(self.params.get("eta", 1.0))

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        # Output (P < 0) up to p_max_w at either port; input up to p_max_w / eta.
        p_max = float(self.params.get("p_max_w", math.inf))
        cap = PortCapability(-p_max, p_max / self.eta, -math.inf, math.inf)
        return {"a": cap, "b": cap}

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        if port not in ("a", "b"):
            raise KeyError(port)
        eta = self.eta
        p = flow.p_w
        other = "b" if port == "a" else "a"
        p_other = -eta * p if p >= 0.0 else -p / eta
        both_ac = all(s.kind is PortKind.AC for s in self.ports)
        return {port: flow, other: PortFlow(p_other, -flow.q_var if both_ac else 0.0)}


class AcEtaTwoPort(EtaTwoPort):
    """Transformer-like AC two-port (passive by default)."""

    ports = (PortSpec("a", PortKind.AC), PortSpec("b", PortKind.AC))
    default_mode = Mode.PASSIVE


class AcDcEtaTwoPort(EtaTwoPort):
    """Rectifier-like two-port: AC port ``a``, DC port ``b`` (regulates the DC bus)."""

    ports = (PortSpec("a", PortKind.AC), PortSpec("b", PortKind.DC))
    default_mode = Mode.VDC


class QuadTwoPort(_Ideal):
    category = Category.CONVERTER
    ports = (PortSpec("a", PortKind.DC), PortSpec("b", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.PASSIVE})
    default_mode = Mode.PASSIVE
    balancing_port = "b"

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        cap = PortCapability(-math.inf, math.inf)
        return {"a": cap, "b": cap}

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        a0 = float(self.params.get("a0_w", 0.0))
        c = float(self.params.get("c_per_w", 0.0))
        if port == "b":
            p_b = flow.p_w
            return {"a": PortFlow(-p_b + a0 + c * p_b * p_b), "b": flow}
        if port != "a":
            raise KeyError(port)
        p_a = flow.p_w
        if c == 0.0:
            p_b = a0 - p_a
        else:
            disc = 1.0 - 4.0 * c * (a0 - p_a)
            if disc < 0.0:
                raise ValueError(f"{self.name}: transfer beyond the loss model range")
            p_b = (2.0 * (a0 - p_a)) / (1.0 + math.sqrt(disc))
        return {"a": flow, "b": PortFlow(p_b)}


# -- schema v1 registration (Params models with extra="forbid") ------------------------------


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoadParams(_P):
    p_w: float = Field(0.0, ge=0.0)
    p_max_w: float = Field(math.inf, ge=0.0)
    profile: DataFile | None = None  # exercises data-file validation only


class AcLoadParams(_P):
    p_w: float = Field(0.0, ge=0.0)
    q_var: float = 0.0
    p_max_w: float = Field(math.inf, ge=0.0)
    s_max_va: float = Field(math.inf, ge=0.0)
    i_max_a: float = Field(math.inf, ge=0.0)


class SourceParams(_P):
    p_w: float = Field(0.0, ge=0.0)
    p_max_w: float = Field(math.inf, ge=0.0)
    p_absorb_max_w: float = Field(0.0, ge=0.0)


class TwoPortParams(_P):
    eta: float = Field(1.0, gt=0.0, le=1.0)
    p_max_w: float = Field(math.inf, gt=0.0)


class QuadParams(_P):
    a0_w: float = Field(0.0, ge=0.0)
    c_per_w: float = Field(0.0, ge=0.0)


def ideal_registry() -> UnitRegistry:
    """Registry with the ideal units (for schema, overlay and migration tests)."""
    reg = UnitRegistry()
    reg.register(IdealLoad, LoadParams)
    reg.register(IdealAcLoad, AcLoadParams)
    reg.register(IdealSource, SourceParams)
    reg.register(IdealAcSource, SourceParams)
    reg.register(EtaTwoPort, TwoPortParams)
    reg.register(AcEtaTwoPort, TwoPortParams)
    reg.register(AcDcEtaTwoPort, TwoPortParams)
    reg.register(QuadTwoPort, QuadParams)
    return reg
