"""Isolated DC/DC converter of the fuel-cell interface (v1 contract; D4.2 Sec. 4.3.2, L1).

Ports ``dc_in`` (fuel-cell stack side) and ``dc_out`` (LVDC). Two-port and efficiency axis as
``DcDcConverter`` (default axis: power at dc_out, as in the reference model). D4.2 converter-only map
(option A): ``quadratic_loss`` at dc_out, p_loss = d0 + d1 |p_out| + d2 p_out^2,
p_in = p_out + p_loss, eta_dcfc = p_out / p_in. With i = -P_dc_out / V_out (current injected
into the LVDC bus, D4.2 i_lvdc) the limits at dc_out are

    -p_max_pu S_out <= P_dc_out <= -p_min_pu S_out                          (static)
    max(-i_max, i_prev - rho_I dt) <= i <= min(i_max, i_prev + rho_I dt)    (LV current, ramp)
    |P_dc_out - P_prev| <= rho_P S_out dt                                    (power ramp)
    0 <= P_dc_in <= V_fc i_fc,max                                            (stack current)
    P_dc_in >= p_in_min_w  (in RUN; the minimum draw holds the least delivery at dc_out)

(the stack-side limits are mapped to dc_out through the loss model; V_fc is the stack-bus
voltage, which a ``FuelCell`` in ``Vdc`` publishes as v_fc(i_prev)). The minimum draw is applied
to the static window first; where the ramps or current limits do not overlap it (for example
the first step from zero), the least delivery that meets the minimum is held, so the stack
never runs below its minimum load (the ramps yield). ``p_in_min_w`` is the
minimum load of the stack (for example P_net(i_min) of the fuel cell): a reference below it
delivers the equivalent of the minimum (``flag_p_min_limit``) and the balancing set of the LVDC
bus absorbs the surplus. The network build warns when a ``FuelCell`` in ``Vdc`` on dc_in has a
larger minimum than ``p_in_min_w``, or when the converter's power ramp at dc_out exceeds the
power ramp of that fuel cell (the stack-side change is larger by the converter loss).

Start-up (WP4, option A): the minimum draw is "armed" once the stack-side draw has reached
``p_in_min_w`` in RUN. After a start through the lifecycle it ramps in: where the minimum and the
ramps do not overlap, the ramps take precedence until the minimum is reached; after that the
minimum takes precedence as above. A converter configured to start in RUN starts armed (WP3
behaviour); leaving RUN or mode ``standby`` disarms it. Optional interlock (``interlock_voltage_windows``): zero
window while the stack voltage is outside [v_fc_min_pu, v_fc_max_pu] or the LV voltage outside
[v_min_pu, v_max_pu].

Modes (reference-model names in brackets): ``P`` (CP; reference at dc_out), ``I`` (CC; current reference
i_lvdc*, positive into LVDC as in D4.2; initial value ``i_set_a``, then the timeline event
``current_reference`` or the supervisor command ``set_current``), ``Vdc`` (CV; regulates dc_out
at v_ref clipped to [v_min_pu, v_max_pu]; ideal regulation at L1, the D4.2 PI voltage loop is
planned for L2 in v1.1, deviation No. 2), ``standby``.

Option A of D4.2 (deviation No. 14): the stack is a ``FuelCell`` in ``Vdc`` on dc_in and the
EMS request goes to this converter (CP or CC). The converter is bidirectional (``p_min_pu``
default -1). A fuel cell cannot absorb power (``absorbs_power = False``): a reverse request that
would feed the stack bus is reduced by the transfer clip of the network balance
(``core.solver``), so no power flows into the stack. Scenarios of option A set ``p_min_pu: 0``,
which closes the reverse window in the converter itself. Option B is ``FuelCellSystem``.
``docs/modules/fc_lvdc_conv.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
    VoltageSetpoint,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import INF, EtaTwoPortBase, clamp, ramp_span
from mcpowersimpy.plant.converters.dcdc_converter import (
    EfficiencyAxis,
    check_axis_quantity,
    two_port_metrics,
)
from mcpowersimpy.plant.efficiency_config import EfficiencySpec

BIG = 1.0e11  # limits at or above this value are treated as absent


class FcLvdcConvParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    efficiency_axis: EfficiencyAxis = Field(default_factory=EfficiencyAxis)
    p_min_pu: float = -1.0
    p_max_pu: float = 1.0
    v_min_pu: float = Field(0.9, gt=0.0)
    v_max_pu: float = Field(1.1, gt=0.0)
    v_fc_min_pu: float = Field(0.0, ge=0.0)
    v_fc_max_pu: float = Field(1.0e9, gt=0.0)
    interlock_voltage_windows: bool = False
    i_max_a: float = Field(1.0e12, gt=0.0)
    i_ramp_a_per_s: float = Field(1.0e12, ge=0.0)
    i_fc_max_a: float = Field(1.0e12, gt=0.0)
    ramp_p_pu_per_s: float = Field(1.0e12, ge=0.0)
    p_in_min_w: float = Field(0.0, ge=0.0)
    i_set_a: float = 0.0

    @model_validator(mode="after")
    def _checks(self) -> FcLvdcConvParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        if self.p_min_pu > self.p_max_pu:
            raise ValueError("p_min_pu exceeds p_max_pu")
        return self


@register_unit(FcLvdcConvParams)
class FcLvdcConv(EtaTwoPortBase):
    category = Category.CONVERTER
    rating_port = "dc_out"
    ports = (PortSpec("dc_in", PortKind.DC), PortSpec("dc_out", PortKind.DC))
    modes = frozenset({Mode.P, Mode.I, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "dc_out"
    reference_port = "dc_out"
    in_port = "dc_in"
    out_port = "dc_out"
    extra_channels = (
        "eta",
        "I_in_A",
        "I_out_A",
        "V_in_V",
        "V_out_V",
        "flag_i_limit",
        "flag_v_window_limit",
        "flag_p_min_limit",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = FcLvdcConvParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)
        self.set_current_reference(c.i_set_a)
        self.i_prev_a = 0.0
        self.p_prev_w = 0.0
        # Minimum draw armed (reached in RUN); armed if configured to start in RUN.
        self.min_armed = self.lifecycle.state.value == "RUN"

    def i_cmd_a(self, ctx: StepContext) -> float:
        c = self.cfg
        d = ramp_span(c.i_ramp_a_per_s, ctx.ramp_dt_s)
        i_ref = self.current_setpoint
        return clamp(clamp(i_ref, self.i_prev_a - d, self.i_prev_a + d), -c.i_max_a, c.i_max_a)

    def window_blocked(self, ctx: StepContext) -> bool:
        c = self.cfg
        v_fc, v_lv = self.bus_of(ctx, "dc_in").v_pu, self.bus_of(ctx, "dc_out").v_pu
        inside = c.v_fc_min_pu <= v_fc <= c.v_fc_max_pu and c.v_min_pu <= v_lv <= c.v_max_pu
        return c.interlock_voltage_windows and not inside

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        out = self.bus_of(ctx, "dc_out")
        s = out.base.s_base_va
        lo, hi = -c.p_max_pu * s, -c.p_min_pu * s
        if self.window_blocked(ctx):
            lo = hi = 0.0
        else:
            if c.p_in_min_w > 0.0:  # minimum stack draw: least delivery at dc_out
                hi = max(lo, min(hi, self.p_other(ctx, "dc_in", c.p_in_min_w)))
            if c.i_max_a < BIG or c.i_ramp_a_per_s < BIG:
                d = ramp_span(c.i_ramp_a_per_s, ctx.ramp_dt_s)
                i_lo = max(-c.i_max_a, self.i_prev_a - d)
                i_hi = min(c.i_max_a, self.i_prev_a + d)
                lo, hi = max(lo, -out.v_v * i_hi), min(hi, -out.v_v * i_lo)
            if c.ramp_p_pu_per_s < BIG:
                d = ramp_span(c.ramp_p_pu_per_s, ctx.ramp_dt_s) * s
                lo, hi = max(lo, self.p_prev_w - d), min(hi, self.p_prev_w + d)
            if c.i_fc_max_a < BIG:
                p_in_max = self.bus_of(ctx, "dc_in").v_v * c.i_fc_max_a
                m_lo, _ = self.map_window(ctx, "dc_in", 0.0, p_in_max)
                lo = max(lo, m_lo)
            # No overlap: once armed, hold the upper bound, the least delivery to the LVDC bus; it
            # meets the minimum draw, which then takes precedence over the ramps and current
            # limits. Before (start-up), hold the ramp-limited bound: the minimum ramps in.
            if lo > hi:
                if self.min_armed:
                    lo = hi
                else:
                    hi = lo
        return {"dc_in": PortCapability(-INF, INF), "dc_out": PortCapability(lo, hi)}

    def network_warnings(self, network: Any) -> list[str]:
        """Minimum draw below the minimum load of a fuel cell in Vdc on the stack bus; power ramp
        above the power ramp of that fuel cell."""
        out: list[str] = []
        for unit, _port in network.ports_at_bus[self.port_buses["dc_in"]]:
            p_min = getattr(unit, "min_net_power_w", None)
            if unit is self or not callable(p_min) or unit.mode is not Mode.VDC:
                continue
            fc_ramp = getattr(getattr(unit, "cfg", None), "ramp_p_pu_per_s", None)
            if fc_ramp is not None and self.cfg.ramp_p_pu_per_s < BIG:
                conv_w_per_s = (
                    self.cfg.ramp_p_pu_per_s
                    * network.buses[self.port_buses["dc_out"]].base.s_base_va
                )
                fc_w_per_s = fc_ramp * unit.cfg.p_rated_w
                if conv_w_per_s > fc_w_per_s * (1.0 + 1.0e-9):
                    out.append(
                        f"unit '{self.name}': power ramp {conv_w_per_s:.6g} W/s at dc_out exceeds "
                        f"the power ramp {fc_w_per_s:.6g} W/s of '{unit.name}'; the stack-side "
                        "change is larger by the converter loss"
                    )
            if p_min() > self.cfg.p_in_min_w * (1.0 + 1.0e-9) + 1.0e-6:
                out.append(
                    f"unit '{self.name}': p_in_min_w = {self.cfg.p_in_min_w:.6g} W is below the "
                    f"minimum load {p_min():.6g} W of '{unit.name}' on the stack bus; a lower "
                    "converter reference leaves the stack bus without a feasible balance"
                )
        return out

    def reference(self, ctx: StepContext) -> PortFlow:
        if self.mode is Mode.I:
            return PortFlow(-self.bus_of(ctx, "dc_out").v_v * self.i_cmd_a(ctx))
        return super().reference(ctx)

    def voltage_setpoint(self) -> VoltageSetpoint:
        return VoltageSetpoint(clamp(self.v_ref_pu, self.cfg.v_min_pu, self.cfg.v_max_pu))

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        i_out = -flows["dc_out"].p_w / max(self.bus_of(ctx, "dc_out").v_v, 1.0e-9)
        i_fc = flows["dc_in"].p_w / max(self.bus_of(ctx, "dc_in").v_v, 1.0e-9)
        extra = two_port_metrics(self, ctx, flows)
        extra["flag_i_limit"] = float(
            (c.i_max_a < BIG and abs(i_out) >= c.i_max_a * (1 - 1e-9))
            or (c.i_fc_max_a < BIG and i_fc >= c.i_fc_max_a * (1 - 1e-9))
        )
        extra["flag_v_window_limit"] = float(self.window_blocked(ctx))
        extra["flag_p_min_limit"] = float(
            c.p_in_min_w > 0.0
            and self.is_running
            and flows["dc_in"].p_w <= c.p_in_min_w * (1.0 + 1.0e-9)
        )
        self.i_prev_a = i_out
        self.p_prev_w = flows["dc_out"].p_w
        if not self.is_running or self.mode is Mode.STANDBY:
            self.min_armed = False
        elif flows["dc_in"].p_w >= c.p_in_min_w * (1.0 - 1.0e-9):
            self.min_armed = True
        return self.finish_metrics(ctx, flows, extra)
