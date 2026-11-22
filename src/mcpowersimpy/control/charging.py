"""Battery charging through a DC/DC converter, issued as a supervisor command (WP1 step 5).

Replaces the v0.1 dispatcher charging plan (battery parameters ``charge_enable``, ``soc_ref``,
``charge_via``, ``k_charge``, ``p_charge_max_pu``). For a battery on bus B, charged through a
converter between B (input port) and the network bus N (output port):

    e = soc_ref - soc;  no command if e <= 0
    p_req = min(p_charge_max_pu, k_charge * e, P_chg,max / S_B)          [pu on S_B]
    P_draw = transfer of the converter from -p_req * S_B at its B port to its N port
    P_draw <= p_max_pu(converter) * S_N

The converter becomes a ``P``-mode follower that draws P_draw from N; the battery (balancing B)
absorbs what the converter delivers, so the charge power follows the converter loss model
exactly. P_chg,max is the battery charge limit from its power, SoC and current limits
(``SupervisorView.battery_charge_w``).

Supervisor ``SocChargePlan`` applies this rule every run with the settings ``soc_ref``,
``k_charge`` and ``p_charge_max_pu`` and the unit roles ``battery`` and ``bess_converter``.
"""

from __future__ import annotations

from typing import Any

from mcpowersimpy.control.interface import SupervisorView
from mcpowersimpy.core.contract import PortFlow, Unit


def charge_via(
    view: SupervisorView,
    battery: Unit,
    converter: Unit,
    soc_ref: float,
    p_charge_max_pu: float,
    k_charge: float,
) -> float:
    """Command charging of ``battery`` through ``converter``; return the draw P_draw in W."""
    batt_bus = battery.port_buses[battery.regulated_port()]
    if view.input_bus(converter) != batt_bus:
        raise ValueError(
            f"charging converter '{converter.name}' must have its input port on the battery "
            f"bus '{batt_bus}' (it is on '{view.input_bus(converter)}')"
        )
    err = float(soc_ref) - view.soc(battery)
    if err <= 0.0:
        return 0.0
    s_b = view.s_base(batt_bus)
    p_req_pu = min(float(p_charge_max_pu), float(k_charge) * err)
    p_req_pu = min(p_req_pu, view.battery_charge_w(battery) / s_b)
    if p_req_pu <= 0.0:
        return 0.0
    flows = converter.transfer(view.ctx, view.input_port(converter), PortFlow(-p_req_pu * s_b))
    draw = flows[view.output_port(converter)].p_w
    s_n = view.s_base(view.output_bus(converter))
    draw = min(draw, max(0.0, view.p_max_pu(converter)) * s_n)
    if draw <= 0.0:
        return 0.0
    view.follow(converter, draw)
    return draw


def apply_soc_charge_plan(view: SupervisorView, cfg: dict[str, Any]) -> dict[str, float]:
    """Supervisor ``SocChargePlan``: charge towards ``soc_ref`` with gain ``k_charge``."""
    battery = view.unit("battery")
    conv = view.unit("bess_converter")
    if battery is None or conv is None:
        raise ValueError("SocChargePlan needs the unit roles 'battery' and 'bess_converter'")
    draw = charge_via(
        view,
        battery,
        conv,
        soc_ref=float(cfg["soc_ref"]),
        p_charge_max_pu=float(cfg.get("p_charge_max_pu", 0.0)),
        k_charge=float(cfg.get("k_charge", 1.0)),
    )
    return {
        "battery_soc": view.soc(battery),
        "bess_charge_commanded": 1.0 if draw > 0.0 else 0.0,
        "bess_charge_draw_w": draw,
    }
