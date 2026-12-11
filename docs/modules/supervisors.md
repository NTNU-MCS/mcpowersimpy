# Baseline supervisors and the legacy view

Modules: `mcpowersimpy.control.interface`, `mcpowersimpy.control.supervisor_factory`,
`mcpowersimpy.control.rule_based_pms_eems`, `mcpowersimpy.control.average_fuel_strategy`,
`mcpowersimpy.control.charging`, `mcpowersimpy.control.eems.strategies`.

Since WP5 the EEMS is a strategy class with the API of `docs/modules/eems_api.md` (observation,
command results, forecast, plan, PMS requests, plugins). The supervisors on this page are the
baselines: `FunctionStrategy` classes around supervisor functions `f(view, settings) -> metrics`
(the WP1 interface, still accepted from plugins). They run every `every_n_steps` plant steps
before the network balance (`docs/modules/engine.md`), read the plant through the legacy
`SupervisorView` (`EemsIO.view`) and act only through commands. Their results are bit-identical
to the WP4 engine. With a measurement layer (`supervisor.observation`), `soc()` and `demand_w()`
return measured values.

## Roles

Units and buses are addressed by role, never by name in the code: `supervisor.units` maps a role
to a unit, `supervisor.bus_roles` a role to a bus. Roles used by the supervisors below:

| Role | Kind | Meaning |
|---|---|---|
| `genset` | unit | generator set whose loading is controlled |
| `dab` | unit | MVDC/LVDC DAB converter (output port: LV side) |
| `bess_converter` | unit | DC/DC converter between the battery bus (input port) and the network |
| `battery` | unit | battery pack |
| `lvdc`, `lvac` | bus | LVDC bus and the LVAC bus fed from it (branch demand) |

## View (read access)

| Method | Value |
|---|---|
| `demand_w(bus)` | sum of the load references at the bus, clipped at 0 (loads in RUN, not off) |
| `unit(role)`, `bus(role)`, `s_base(bus)` | lookup |
| `output_port(u)`, `input_port(u)`, `output_bus(u)`, `input_bus(u)` | two-port sides; the output port is the regulated port |
| `p_max_pu(u)` | configured static output limit (parameter `p_max_pu`) |
| `eta_at(u, p_pu)` | efficiency of a two-port at \|p_pu\| on the S_base of its efficiency-axis bus |
| `battery_range_w(b)`, `battery_discharge_w(b)`, `battery_charge_w(b)` | battery power range from the power, SoC and current limits, without the current ramp |
| `reverse_cap_pu(u)` | reverse output magnitude limit of a converter |
| `soc(b)` | state of charge |

## Commands

| Command | Effect until the next supervisor run |
|---|---|
| `limit_output(u, p_max_pu)` | the output port delivers at most p_max_pu * S_base (commanded limit `p_min_w = -p_max_pu S_base`) |
| `follow_output(u, p_pu)` | mode `P` with reference -p_pu * S_base at the output port (p_pu < 0: reverse flow) |
| `follow(u, p_w)` | mode `P` with port-power reference p_w at `ref_port` |
| `set_current(u, i_a)` | mode `I` with the current reference i_a in A (quantity and sign of the type's `i_set_a`; types with mode `I` only) |
| `set_tap(u, tap_index)` | tap position of a unit with a tap changer (`AcTransformer`; clipped to its tap range); the configured tap returns on restore (WP4) |
| `commands.voltage(u, v_pu, f_pu)` | balancing setpoint of a unit in a balancing mode (WP5, EEMS v*); the configured `v_ref_pu`, `f_ref_pu` return on restore |

A unit holds one reference command per run; the last of `follow` and `set_current` wins. On
restore the configured mode, power reference, current reference and tap return. The output port
is the class default `Unit.output_port()`, independent of a grid-forming mode or a regulated-port
choice (WP4).

A unit in mode `P` or `I` leaves the balancing set of its island; the other balancing units of the
island take over. A command that leaves an energised island without balancing unit stops the
run (`TopologyError`).

## Supervisor types

`RuleBasedPmsEems` (genset-cap peak shaving and low-load recharge) and
`AverageFuelStrategicLoadingPms` (strategic loading after Miyazaki et al., 2016) keep the
decision logic of v0.1. Their outputs changed from parameter writes to commands:

| v0.1 (parameter write, restored after the step) | v1 command |
|---|---|
| `dab.p_max_pu = x` | `limit_output(dab, x)` |
| `dab.manual_setpoint = true`, `dab.p_ref_pu = r` | `follow_output(dab, r)` |
| battery `charge_enable`, `charge_via`, `soc_ref`, `p_charge_max_pu`, `k_charge` | charge command (below) |
| bus demand of the literal buses `LVDC`, `LVAC` | `demand_w` of the bus roles `lvdc`, `lvac` |
| v0.1 default unit names when a role is missing | no default: a missing role disables the action |

`GensetPeakShaving` (WP8) is not a supervisor function: it is a native EEMS API strategy
configured by unit lists (`docs/modules/genset_peak_shaving.md`).

`SocChargePlan` applies the charge command every run with the settings `soc_ref`, `k_charge`
and `p_charge_max_pu` (migrated v0.1 battery charging plans).

Strategic-loading fuel rate (WP8). `AverageFuelStrategicLoadingPms` evaluates the fuel rate of
its candidates with a memo per operating point (the candidate grid evaluates each point once;
results unchanged). Two opt-in settings in `average_fuel_strategy` (defaults keep C3 unchanged):

| Setting | Default | Meaning |
|---|---|---|
| `fuel_basis` | `legacy` | `legacy`: SFOC on the electrical output on `s_rating_va`, no generator loss (the v0.1 mapping); `plant`: the genset's own `fuel_rate_at` (losses, `fuel_power_basis`, `engine_rated_power_w`), the mapping the plant books its fuel with |
| `bound_candidates_to_sfoc_range` | `false` | `false`: candidates unbounded (as before); `true`: charge and discharge points whose SFOC argument lies outside the curve's data points are skipped (no decision on an extrapolated curve) |

Test: `tests/integration/test_average_fuel_options.py` (a 600 s window of C3 on a convex SFOC
curve runs a full strategic-loading cycle with each combination; memo and plant basis by hand).

## Charge command

For a battery on bus B, charged through a converter between B (input port) and the network bus
N (output port), on S_B and S_N:

    e = soc_ref - soc;  no command if e <= 0
    p_req = min(p_charge_max_pu, k_charge * e, P_chg,max / S_B)
    P_draw = power at the N port of the converter for -p_req * S_B at its B port (transfer)
    P_draw <= p_max_pu(converter) * S_N

The converter becomes a `P`-mode follower drawing P_draw from N; the battery, balancing B,
absorbs what the converter delivers. v0.1 computed the same draw with two fixed-point iterations
of the efficiency and commanded the battery separately; the residual of that approximation is
gone (charged energy differs by less than 4e-5 relative in the generic scenarios).

Hand check (`tests/integration/test_charging.py`, `tests/fixtures/scenarios/subsystems/bess_charge`): soc 0.30,
soc_ref 0.80, k_charge 1, p_charge_max_pu 0.10, S_B = 1 MVA, constant eta 0.97: p_req = 0.10 pu,
the battery takes 100 kW and the converter draws 100 / 0.97 = 103.093 kW from LVDC.

## Parity with v0.1

The SST vessel cases C2 (`RuleBasedPmsEems`) and C3 (`AverageFuelStrategicLoadingPms`) reproduce
the v0.1 regression KPIs within 1.1e-5 relative (fuel within 7e-9), the 6 h average-fuel mission
`sst_vessel_bess_avg_fuel_duration` within 1e-10 (`tests/regression`).

## References

- M. R. Miyazaki, A. J. Sørensen and B. J. Vartdal, "Reduction of Fuel Consumption on Hybrid
  Marine Power Plants by Strategic Loading With Energy Storage Devices," IEEE Power and Energy
  Technology Systems Journal, 2016.
- WP1 decision D5 (supervisors issue commands; bus-role mapping).
