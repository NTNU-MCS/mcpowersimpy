"""Charging towards a SoC reference through a DC/DC converter (EEMS API).

``SocChargePlan`` charges a battery on bus B through a converter between B (input port) and the
network bus N (output port). Per EEMS run, with s the present SoC (``io.soc``):

    e = soc_ref - s;  no command if e <= 0
    p_req = min(p_charge_max_pu, k_charge e, P_chg,max / S_B)          [pu on S_B]
    P_draw = output-port power of the converter for -p_req S_B at its B port (``io.transfer``)
    P_draw <= max(0, rating_w(converter))     [W; p_max_pu S_N for converters, rating_port N]

with P_chg,max the charge window of the battery port in the present step (upper end of its
``capability``: power, SoC, current and current-ramp limits). Ports, buses and the converter
rating come from ``io.observe()``. The converter becomes a ``P``-mode follower that draws P_draw
from N (``io.refs.p``); the battery (balancing B) absorbs what the converter delivers, so the
charge power follows the converter loss model exactly.

Roles (``supervisor.units``): ``battery`` and ``bess_converter``. Settings
(``supervisor.config``): ``soc_ref`` (required), ``k_charge`` (default 1) and ``p_charge_max_pu``
(default 0). Logged: ``battery_soc``, ``bess_charge_commanded`` (1 when a draw is commanded) and
``bess_charge_draw_w``. Module page: ``docs/modules/supervisors.md``.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.control.eems.api import EemsStrategy, Observation, UnitObs


class SocChargeConfig(BaseModel):
    """``supervisor.config`` of ``SocChargePlan`` (strict)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    soc_ref: float = Field(gt=0.0, le=1.0)
    k_charge: float = Field(1.0, ge=0.0)
    p_charge_max_pu: float = Field(0.0, ge=0.0)


class SocChargePlan(EemsStrategy):
    """Charging towards a SoC reference through a converter."""

    config_model = SocChargeConfig

    def _unit(self, obs: Observation, role: str) -> UnitObs:
        name = self.io.roles.unit(role)
        if name is None:
            raise ValueError("SocChargePlan needs the unit roles 'battery' and 'bess_converter'")
        return obs.units[name]

    def step(self, t_s: float) -> Mapping[str, float]:
        obs = self.io.observe()
        battery = self._unit(obs, "battery")
        conv = self._unit(obs, "bess_converter")
        if battery.output_port is None:
            raise ValueError(f"battery '{battery.name}' has no output port")
        out = conv.output_port
        inputs = [p for p in conv.ports if p != out]
        if out is None or len(inputs) != 1:
            raise ValueError(f"unit '{conv.name}' is not a two-port")
        inp = inputs[0]
        batt_bus = battery.ports[battery.output_port].bus
        if conv.ports[inp].bus != batt_bus:
            raise ValueError(
                f"charging converter '{conv.name}' must have its input port on the battery "
                f"bus '{batt_bus}' (it is on '{conv.ports[inp].bus}')"
            )
        soc = self.io.soc("battery")
        if soc is None:
            raise ValueError(f"unit '{battery.name}' has no state of charge")
        draw = 0.0
        cfg: SocChargeConfig = self.config
        err = float(cfg.soc_ref) - soc
        if err > 0.0:
            s_b = self.io.bases[batt_bus].s_base_va
            p_chg_max = max(0.0, battery.capability[battery.output_port][1])
            p_req_pu = min(float(cfg.p_charge_max_pu), float(cfg.k_charge) * err, p_chg_max / s_b)
            if p_req_pu > 0.0:
                draw = self.io.transfer("bess_converter", inp, -p_req_pu * s_b)[out]
                if conv.rating_w is not None:
                    draw = min(draw, max(0.0, conv.rating_w))
                if draw > 0.0:
                    self.io.refs.p("bess_converter", draw)
                else:
                    draw = 0.0
        return {
            "battery_soc": soc,
            "bess_charge_commanded": 1.0 if draw > 0.0 else 0.0,
            "bess_charge_draw_w": draw,
        }
