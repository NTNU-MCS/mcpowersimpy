from __future__ import annotations
from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext


class DCLinkConverter(Unit):
    """
    Generic DC-DC link: draws power from in_bus and injects to out_bus. (Should be replaced with DAB converter)
    Setpoint is on *output power* (per-unit on out_bus base): setpoint.<name>.p_pu

    params:
      in_bus: str
      out_bus: str
      p_max_pu: float           # max output in pu (on out_bus base)
      eta: float                # efficiency (0..1), constant for Step 5
    """

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])

        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        eta = float(self.params.get("eta", 0.98))
        eta = max(1e-6, min(eta, 1.0))

        p_max_pu = float(self.params.get("p_max_pu", 1.0))
        p_set_out_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        p_set_out_pu = max(0.0, min(p_set_out_pu, p_max_pu))

        # Output power in W (on out-bus base)
        p_out_w = base_out.p_from_pu(p_set_out_pu)

        # Input power in W (includes losses)
        p_in_w = p_out_w / eta
        p_loss_w = p_in_w - p_out_w

        injections = [
            BusInjection(bus=in_bus, p_w=-p_in_w),   # draw from upstream
            BusInjection(bus=out_bus, p_w=+p_out_w), # supply downstream
        ]

        metrics = {
            "p_out_w": p_out_w,
            "p_in_w": p_in_w,
            "p_loss_w": p_loss_w,
            "eta": eta,
            "p_out_pu": p_set_out_pu,                        # on out bus base
            "p_in_pu": base_in.p_to_pu(p_in_w),              # on in bus base
        }
        return StepResult(injections=injections, metrics=metrics)
