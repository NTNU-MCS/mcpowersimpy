from __future__ import annotations
from mcpowersimpy.plant_modules.power_converters.converter_base import ConverterBase
from mcpowersimpy.core.units import StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.efficiency import ConstantEfficiency


class BidirDCLinkConverter(ConverterBase):
    """
    Bidirectional DC link converter.

    Convention:
      - ctx.setpoints_pu[name] is p_out_pu on out_bus base.
      - p_out_pu > 0: power flows in_bus -> out_bus
      - p_out_pu < 0: power flows out_bus -> in_bus
    """
    
    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])

        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        p_max_pu = float(self.params.get("p_max_pu", 1.0))
        p_set_out_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        p_set_out_pu = max(-p_max_pu, min(p_set_out_pu, p_max_pu))

        p_out_w = base_out.p_from_pu(p_set_out_pu)
        op = self._output_operating_point(ctx, p_out_w)
        eta = self.eta_at(ctx, p_set_out_pu)

        if p_out_w >= 0.0:
            # in -> out
            p_in_w = p_out_w / eta
            p_loss_w = p_in_w - p_out_w
            injections = [
                BusInjection(bus=in_bus, p_w=-p_in_w),
                BusInjection(bus=out_bus, p_w=+p_out_w),
            ]
        else:
            # out -> in (charging direction)
            p_from_out_w = -p_out_w
            p_to_in_w = eta * p_from_out_w
            p_loss_w = p_from_out_w - p_to_in_w
            injections = [
                BusInjection(bus=out_bus, p_w=p_out_w),   # negative injection on out bus (draw)
                BusInjection(bus=in_bus, p_w=+p_to_in_w),
            ]
            p_in_w = p_to_in_w

        metrics = {
            "p_out_w": p_out_w,
            "p_in_w": p_in_w,
            "p_loss_w": p_loss_w,
            "eta": eta,
            "p_out_pu": p_set_out_pu,
            "p_in_pu": base_in.p_to_pu(p_in_w),
            "output_current_a": op["output_current_a"],
            "output_voltage_v": op["output_voltage_v"],
        }
        return StepResult(injections=injections, metrics=metrics)