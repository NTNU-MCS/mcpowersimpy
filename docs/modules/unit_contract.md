# Unit contract

Modules: `mcpowersimpy.core.contract`, `mcpowersimpy.core.lifecycle`.

The unit contract is the local-control interface between plant units and the network solver
(D4.2 Sec. 6.3, "Module I/O contracts"). Every unit of the v1 engine implements it. The solver
and the supervisors use only this interface.

## Ports

A unit type declares named ports (`PortSpec`), each of kind `DC` or `AC`, or bus-following
(`kind=None`): the port then takes the kind of the bus it is attached to, resolved per instance
(`Unit(..., port_kinds=...)`, passed by the scenario build). Loads and the ideal power source use
a bus-following port `terminal`. The scenario maps every port to a bus of the same kind.
Port names of the plant units: `terminal`, `dc`, `ac`, `dc_in`/`dc_out`, `mv`/`lv`,
`primary`/`secondary`.

## Sign convention and loss closure

Port power is positive from the bus into the unit (D4.2 Sec. 6.3; deviation No. 1).

| Quantity | Definition |
|---|---|
| Port active power | P_k > 0: the unit consumes from the bus; P_k < 0: the unit supplies the bus |
| Unit loss | P_loss = sum_k P_k + P_int >= 0 |
| Bus balance (L1) | sum of P_k over all ports attached to the bus = 0 |

P_int (`Unit.internal_power_w`) is the internal electrical source power. It is positive when the
internal source delivers electrical power into the unit, so for a source the port power is
negative and P_int positive:

| Unit | P_int | Sign |
|---|---|---|
| Generator set | air-gap power | > 0 when generating |
| Battery | OCV * i_eff - P_C (i_eff = i discharging, eta_c i charging; WP8) | > 0 when discharging, < 0 when charging |
| Fuel cell | gross stack power v_fc * i_fc | >= 0 |
| Load (consumer) | -P_useful, the useful power leaving the electrical domain | <= 0 |
| Converters | 0 | |

Chemical fuel and hydrogen energy are not part of loss closure; they enter the fuel KPIs. For
converters the loss is the plain sum of port powers. A load's useful power (propulsion shaft,
hotel service) leaves the electrical domain: an ideal load (`ConstantPowerLoad`,
`TimeSeriesLoad`) has P_useful = P_port and loss 0; a load with a drive model has
P_useful = P_shaft (eta_drv P_port for one stage), so that its loss is the drive loss (D4.2
p_loss,drv; WP2, drive chain WP6, `load_traces.md`). P_int is logged as channel
`P_int_W` next to `P_loss_W`. For the battery, P_C = v_p (i - v_p / r_p) is the power stored in
the polarization capacitor, so that P_loss = r0 i^2 + v_p^2 / r_p + (1 - eta_c) OCV |i| (on
charge) stays non-negative when the current reverses; P_C is logged as `P_cap_W`, OCV * i_eff as
`P_ocv_W` and the charge-efficiency loss as `P_eta_c_W` (`battery_pack.md`; WP8: until WP7
P_int was OCV * i - P_C, which left the (1 - eta_c) part of the charge out of the loss closure).

`internal_power_w(flows, ctx)` and `loss_w(flows, ctx)` take the step context for units whose
P_int depends on the bus state (generator set: stator loss with the bus voltage). They are pure:
they use the unit state at the start of the step.

Example: a battery discharging 40 kW into its bus with 1 kW internal loss has P_dc = -40 kW,
P_int = 41 kW and P_loss = -40 + 41 = 1 kW.

`check_port_flows` verifies, for one unit and one set of flows: all declared ports present and no
others, finite values, Q = 0 on DC ports, and a finite P_loss >= -tol (default 1e-6 W).

## Reactive power and limits

AC ports carry Q_k (positive from the bus into the unit) as bookkeeping at L1. Q does not enter
the active-power balance. It enters the port limits:

- apparent power: S_k = sqrt(P_k^2 + Q_k^2)
- DC port current: I_k = |P_k| / V
- AC port current (three phase, V = line-to-line): I_k = S_k / (sqrt(3) V)

`capability(ctx)` returns a `PortCapability` per port for the present step: active-power range
[p_min, p_max], reactive-power range [q_min, q_max], apparent-power limit s_max and current limit
i_max. Ramp limits, SoC and C-rate envelopes enter through these ranges. `violations()` lists the
limits a flow exceeds.

Commanded limits: a supervisor may restrict the active-power range of a port for the present
step (`set_limit(port, p_min_w, p_max_w)`, cleared by the engine before the next supervisor run).
The solver uses `limited_capability(ctx)`, the capability intersected with the commanded window;
if the window lies outside the physical range, the range collapses to the nearest physical bound
(`PortCapability.restrict`). Commands never change unit parameters.

Hand check (test `test_ac_current_and_apparent_power_hand_calculation`): P = 300 kW,
Q = 400 kvar at 690 V gives S = 500 kVA and I = 500e3 / (sqrt(3) 690) = 418.37 A.

## Bus voltage at L1

At L1 each bus is held at the setpoint of its balancing unit: v_ref, and f_ref on AC
(`Unit.voltage_setpoint()`, unit fields `v_ref_pu` and `f_ref_pu`, default 1). The network writes
the value into `BusState.v_pu` and `BusState.f_pu`; units use it for currents and current limits.
A bus in a passive island without its own balancing unit takes the island's per-unit setpoint.
At L2 the DC-link voltage and the AC frequency are planned to be integrated instead.

## Control modes

| Mode | Meaning | Balancing |
|---|---|---|
| `P` | follow a power reference at a named port | no |
| `I` | follow a current reference | no |
| `Vdc` | regulate a DC bus voltage | yes |
| `Vf` | form an AC bus (voltage and frequency) | yes |
| `droop` | share the balancing of a bus by a static droop law | yes |
| `standby`, `off` | no power | no |
| `passive` | no control (transformer, cable); flows follow from the network | no |

Each unit type supports a subset; `set_mode` rejects other modes. A unit balances its bus only in
a balancing mode and in lifecycle state RUN (`Unit.is_balancing`). A two-port declares which port
it regulates (`balancing_port`).

Regulated port (WP4). `regulated_port()` is, in this order: the instance choice among the type's
`balancing_ports` (unit field `regulated_port`, or `set_mode(mode, port)` and the `port` of a
`mode` event; kept across mode changes until changed), the type's port for the present mode
(`mode_ports`, for example `Vf` and `droop` on the AC port of the AFE), and `balancing_port`.
`Vdc` needs a DC port and `Vf` an AC port. `output_port()` is the class default
(`balancing_port`) and does not follow the mode or the instance choice; supervisors use it as
the output port. The instance choice is part of the topology key. Two-port converters state
their active-power window at their output port; when they regulate the other port,
`limited_capability` maps the window to it through the loss model
(`EtaTwoPortBase.limited_capability`). Types with a choice: `DABMvdcLvdcConverter` (`lv`
default, `mv` to hold the MVDC bus). Types with mode ports: `AFEMvacMvdcConverter` (grid-forming,
deviation No. 15).

Network roles in the balance solver (`docs/modules/network_balance.md`):

- **Follower** (`P`, `I`): its flow at `ref_port()` is `reference(ctx)` clipped to the capability
  of that port. `set_reference(p, q)` sets the reference (the unit field `reference` gives
  the initial value); units with profiles override `reference`. In mode `I`,
  `set_current_reference(i_a)` sets the current reference (initial value: the type's
  `i_set_a`); the type converts it to the port power and documents the quantity and sign.
  Types without mode `I` reject it.
- **Balancing** (`Vdc`, `Vf`, `droop`): delivers a share of its island's balance at
  `regulated_port()`. Several balancing units in one island share by `balance_priority` (lower
  first, distinct values) or by a `Droop` law (D = p0_w + k_w * delta). A type with
  `derives_droop` builds its law from its own parameters when the scenario gives none; an
  `isochronous` unit holds the reference in a mixed droop set (`network_balance.md`).
- **Passive**: two-port whose flows follow from the node balances.

Per-unit priorities: `shed_priority` (loads) and `curtail_priority` (sources in `P` mode),
integers >= 0, default 0 (never shed or curtailed); higher values are acted on first.

Class attributes `accepts_reference` (default True) and `reference_p_min_w` (default
-inf, W, port-power sign) state whether a follower type uses power references and the
lowest admissible one; the scenario check rejects references outside them (WP7).

## Methods

| Method | Purpose |
|---|---|
| `capability(ctx)` | admissible region of every port for this step |
| `set_limit()`, `clear_limits()`, `limited_capability(ctx)` | commanded active-power windows |
| `set_derate(q)`, `derate` | derated operation: the output window is limited to q (0 to 1) times its static window (capability without ramp limits), until changed (WP4; Reddy et al. 2023) |
| `regulated_port()`, `output_port()`, `port_override` | regulated port (mode and instance choice) and class output port (WP4) |
| `transfer(ctx, port, flow)` | flows at all ports given the flow at one port, through the loss model; pure |
| `commit(ctx, flows, dt)` | advance internal states (SoC, fuel, ramps) and return SI metrics |
| `channels()` | metric names declared before the run |
| `voltage_setpoint()` | setpoint held on the regulated bus |
| `reference(ctx)`, `set_reference()` | follower reference at `ref_port()` |
| `set_current_reference()`, `current_setpoint` | current reference of mode `I` (A) |
| `internal_power_w(flows, ctx)`, `loss_w(flows, ctx)` | internal source power and unit loss |
| `flags()` | READY, RUN, FAULT, LIMITING, GFM_ROLE, GFL_ROLE |
| `attach(buses)` | called once by the network with its buses (for example to read a port bus base); default no-op |
| `network_warnings(network)` | configuration warnings that need the whole network, issued by `build_network` (for example an FC converter minimum below the stack minimum); default none |
| `state_label(state)` | type-specific name of a lifecycle state (class attribute `state_labels`; default the generic name) |
| `summary_kpis()` | run-level unit KPIs for `kpis.units.<name>` of the run summary; default none |
| `ratings(buses)` | static ratings in SI for the run record (`run.json` unit `ratings`, `docs/modules/logging.md`); plant units derive the window and ramp from `p_min_pu`, `p_max_pu`, `ramp_p_pu_per_s` on the S_base of the bus of their class attribute `rating_port`; default none |

Class attribute `kpi_channels`: unit metrics recorded in the `kpi` log profile besides the port
powers and the loss (`docs/modules/logging.md`). `commit` must return exactly the metrics named
by `channels()`; the engine stops a run otherwise.

`port_channels` and `port_metrics` give the standard metrics: `<port>.P_W` and `<port>.p_pu`
(per unit on the S_base of the port's bus), `<port>.Q_var` and `<port>.q_pu` on AC ports,
`P_int_W` and `P_loss_W`.

Flags: READY is set in READY and RUN; GFM_ROLE is set while balancing in RUN; GFL_ROLE while
following a reference (`P`, `I`) in RUN.

## Categories

`producer`, `converter`, `consumer`, `storage`. The category is taxonomy and defaults only;
network behaviour follows ports and mode.

## Lifecycle

States OFF, PRECHARGE, READY, RUN, STOPPING, FAULT (D4.2 "PRECHARGE, READY, RUN, STOPPED; FAULT is
latched and requires RESET"; STOPPED is named OFF, deviation No. 6). Only RUN delivers power.
Types may name the states differently through `state_labels` without new generic states (for
example the D4.2 fuel-cell states, deviation No. 12, `fuel_cell.md`).

| From | Event | To |
|---|---|---|
| OFF | START | PRECHARGE |
| PRECHARGE | timer `precharge_s` | READY |
| PRECHARGE | STOP | OFF |
| READY | RUN | RUN |
| READY | STOP | OFF |
| RUN | STOP | STOPPING |
| STOPPING | timer `stopping_s` | OFF |
| any | TRIP | FAULT (latched, first fault code kept) |
| FAULT | RESET | OFF |

A zero timer expires immediately. A command not allowed in the present state is rejected
(`command` returns False and the rejection is counted); a run does not stop on it. Every state
change is recorded as `(t, from, to, cause)` for the event log. Units start in RUN unless
configured otherwise.

Lifecycle commands from the timeline and the PMS pass the PMS plant operations (WP4,
`pms_fsm.md`): start permissives (guards before START and RUN), rule interlocks (for example a
trip cascade or a delayed protection trip), and the bus-loss interlock that stops the running
sources, converters and storage units of an energised island that lost its last balancing unit.
Consumers are not stopped by the bus-loss interlock or by a sequence's emergency stop unless
`include_consumers: true` is set: a load that loses its supply keeps its demand, booked as
unserved power (blackout KPI).

## Tests

`tests/unit/test_contract.py`, `tests/unit/test_lifecycle.py`, `tests/unit/test_commands.py`;
ideal test units in `tests/ideal_units.py`.

## References

- STEESMAT D4.2, "Report on Model System Draft", Sec. 6.3 (module I/O contracts) and the module
  lifecycle and step pattern (evaluate, aggregate, commit).
- `docs/d42_deviations.md`, entries No. 1 and No. 6.
