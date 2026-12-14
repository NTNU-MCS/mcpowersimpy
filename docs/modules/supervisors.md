# Built-in strategies and the command interface

Modules: `mcpowersimpy.control.supervisor_factory`, `mcpowersimpy.control.interface`,
`mcpowersimpy.control.eems.strategies`.

The EEMS is a strategy class with the API of `docs/modules/eems_api.md` (observation, plant-model
estimates, command results, forecast, plan, PMS requests, plugins). It runs every
`every_n_steps` plant steps before the network balance (`docs/modules/engine.md`) and acts only
through commands. This page lists the built-in strategies and the command set the engine applies.

## Built-in strategies

`supervisor_factory.SUPERVISORS` maps the built-in names of `supervisor.type` to their classes;
plugins add names through the entry-point group `mcpowersimpy.strategies`.

| Name | Module | Purpose |
|---|---|---|
| `GensetPeakShaving` | `control.eems.strategies.peak_shaving` | Generic rule-based EEMS: genset peak shaving and low-load recharge by BESS converters, configured by unit lists (`docs/modules/genset_peak_shaving.md`) |
| `SocChargePlan` | `control.eems.strategies.soc_charge` | Charging of a battery towards a SoC reference through a DC/DC converter (below) |

Both are rule-based baselines. The D4.2 KPI targets are assessed with optimised strategies in
T4.4; such strategies (including strategic loading with genset disconnection after Miyazaki et al.,
2016) are planned as plugins (v1.1 or T4.4).

## Commands

The reference sink of the API (`io.refs`) collects the commands of one EEMS run in
`control.interface.Commands`:

| Command | Effect until the next EEMS run |
|---|---|
| `follow(u, p_w)` | mode `P` with port-power reference p_w at `ref_port` (`io.refs.p`, `io.refs.p_out`) |
| `follow_current(u, i_a)` | mode `I` with the current reference i_a in A (quantity and sign of the type's `i_set_a`; types with mode `I` only; `io.refs.i`) |
| `limit(u, port, p_min_w, p_max_w)` | commanded power window of a port (`io.refs.limit`: output delivers at most p_max_pu S_base) |
| `tap(u, tap_index)` | tap position of a unit with a tap changer (`AcTransformer`; clipped to its tap range; `io.refs.tap`) |
| `voltage(u, v_pu, f_pu)` | balancing setpoint of a unit in a balancing mode (`io.refs.v`) |

A unit holds one reference command per run; the last of `follow` and `follow_current` wins. On
restore the configured mode, power reference, current reference, tap and setpoints return. The
output port is the class default `Unit.output_port()`, independent of a grid-forming mode or a
regulated-port choice (WP4).

A unit in mode `P` or `I` leaves the balancing set of its island; the other balancing units of the
island take over. A command that leaves an energised island without balancing unit stops the
run (`TopologyError`).

## SocChargePlan

Roles (`supervisor.units`): `battery` and `bess_converter`. Settings (`supervisor.config`, strict):
`soc_ref` (required), `k_charge` (default 1) and `p_charge_max_pu` (default 0).

For a battery on bus B, charged through a converter between B (input port) and the network bus
N (output port), on S_B and S_N, per EEMS run with s the present SoC (`io.soc`):

    e = soc_ref - s;  no command if e <= 0
    p_req = min(p_charge_max_pu, k_charge * e, P_chg,max / S_B)
    P_draw = power at the N port of the converter for -p_req * S_B at its B port (io.transfer)
    P_draw <= max(0, rating_w(converter))        (p_max_pu * S_N for a DC/DC converter)

with P_chg,max the charge window of the battery port in the present step (upper end of its
`capability` in the observation: power, SoC, current and current-ramp limits); ports, buses and
the converter rating come from `io.observe()`. The converter becomes a `P`-mode follower drawing P_draw from N
(`io.refs.p`); the battery, balancing B, absorbs what the converter delivers, so the charge power
follows the converter loss model exactly. Logged: `supervisor.battery_soc`,
`supervisor.bess_charge_commanded` and `supervisor.bess_charge_draw_w`.

Hand check (`tests/integration/test_charging.py`, `tests/fixtures/scenarios/subsystems/bess_charge`):
soc 0.30, soc_ref 0.80, k_charge 1, p_charge_max_pu 0.10, S_B = 1 MVA, constant eta 0.97:
p_req = 0.10 pu, the battery takes 100 kW and the converter draws 100 / 0.97 = 103.093 kW from
LVDC.

## References

- M. R. Miyazaki, A. J. Sørensen and B. J. Vartdal, "Reduction of Fuel Consumption on Hybrid
  Marine Power Plants by Strategic Loading With Energy Storage Devices," IEEE Power and Energy
  Technology Systems Journal, 2016.
- WP1 decision D5 (supervisors issue commands; bus-role mapping).
