from __future__ import annotations

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.efficiency import build_efficiency_model, ConstantEfficiency


class ConverterBase(Unit):
    """
    Generic dispatch-driven converter:
      - draws power from in_bus
      - injects power to out_bus
      - setpoint is output power in pu (on out_bus base): setpoint.<name>.p_pu

    Required params:
      in_bus: str
      out_bus: str

    Optional params:
      p_max_pu: float                 # max output pu (on out_bus base)
      efficiency: dict                # {"type": "constant", "eta": 0.98} or pwl_1d...
      eta: float                      # legacy shortcut for constant eta
    """

    def _eff_model(self):
        eff_cfg = self.params.get("efficiency", None)
        if isinstance(eff_cfg, dict):
            return build_efficiency_model(eff_cfg)

        # legacy support
        if "eta" in self.params:
            return ConstantEfficiency(float(self.params.get("eta", 0.98)))

        return ConstantEfficiency(0.98)

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])

        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        p_max_pu = float(self.params.get("p_max_pu", 1.0))
        p_set_out_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        p_set_out_pu = max(0.0, min(p_set_out_pu, p_max_pu))

        eff = self._eff_model()
        eta = eff.eta(p_set_out_pu)

        # Output power (SI) on out bus base
        p_out_w = base_out.p_from_pu(p_set_out_pu)

        # Input power (SI) includes losses
        p_in_w = p_out_w / eta
        p_loss_w = p_in_w - p_out_w

        injections = [
            BusInjection(bus=in_bus, p_w=-p_in_w),
            BusInjection(bus=out_bus, p_w=+p_out_w),
        ]

        metrics = {
            "p_out_w": p_out_w,
            "p_in_w": p_in_w,
            "p_loss_w": p_loss_w,
            "eta": eta,
            "eff_model": 0.0,  # placeholder (CSV is float-only); see note below
            "p_out_pu": p_set_out_pu,                # on out bus base
            "p_in_pu": base_in.p_to_pu(p_in_w),      # on in bus base
        }
        return StepResult(injections=injections, metrics=metrics)
