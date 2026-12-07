# Power management: state machine, plant operations, guards and interlocks

Modules: `mcpowersimpy.control.pms.sequencer`, `control.pms.plant_ops`, `control.pms.guards`,
`control.pms.interlocks`. Scenario block `pms` (`scenario_schema.md`).

## State machine with start/stop sequences

Module `mcpowersimpy.control.pms.sequencer`; scenario block `pms.sequences` (D4.2 Sec. 5.2,
Tables 2 and 3, and Sec. 5.2.1). The machine runs every `pms.every_n_steps` plant steps, after
the timeline and before the interlocks.

**States.** IDLE (0), STARTING (1), RUN (2), STOPPING (3), FAULT (4), with the active sequence as
the operating mode (for example `gfm`, `gfl`). D4.2 names the states PRECHECK, BESS_ON, FC_ARMED,
DAB_ON, AFE_ON, RUN, STOPPING, FAULT; here the start states are the steps of a sequence, named in
the scenario, so no case-specific name enters the core (deviation No. 16). The generic SST
scenarios use the D4.2 names.

**Steps.** A step (`name`, `do`, `wait`, `timeout_s`) applies its actions `do` once on entry and
waits until every `wait` condition holds and every unit started with `run_when_ready` runs; then
the next step is entered (one transition per tick). Actions are the plant actions of the
timeline, with three options: `lifecycle` with `run_when_ready` (START when the unit's
permissives hold, deferred until then, and RUN as soon as it is READY), `mode` with `handover`
(see roles), and `reference` with `ramp_w_per_s` (the PMS moves the configured reference at that
rate). START of a unit that is already starting, ready or running, and STOP of a unit that is
already off, stopping or tripped, count as done. Wait conditions are the guards above and
`dwell_s` (time in the step).

**Transitions** (t: time of the tick; t_s: entry time of the present step):

| From | Event or guard | To |
|---|---|---|
| IDLE | `pms start <sequence>` | STARTING, first start step |
| STARTING (i) | waits hold | STARTING (i + 1); after the last step RUN |
| STARTING (i) | t - t_s >= `timeout_s` | alarm TIMEOUT:<step>; `on_timeout: stop` (default): STOPPING, then FAULT; `trip`: emergency stop, FAULT |
| STARTING | trip of a sequence unit | alarm TRIP:<unit>; STOPPING, then FAULT |
| STARTING, RUN | `pms stop` | STOPPING, first stop step, then IDLE |
| RUN | trip of a sequence unit | fault rule (below) |
| STOPPING (j) | waits hold | STOPPING (j + 1); after the last step IDLE (or FAULT after a fault or timeout) |
| STOPPING (j) | timeout | alarm; emergency stop, FAULT |
| FAULT | `pms reset` | RESET of the faulted sequence units, IDLE |

The stop sequence is the safe state of D4.2 ("Timeouts raise TIMEOUT and fall back to a safe
state"): it can run from any start step, because actions on units that are already off count as
done. The emergency stop sends STOP to every sequence unit that is starting, ready or running in
one tick, except consumers unless `emergency_stop: {include_consumers: true}` (see loads on a
lost bus below). Commands in other states are rejected and counted.

**Fault handling** (D4.2: "RUN to STOPPING on STOP command or fault; any to FAULT on trip").
`faults` rules name units and a reaction to their trip (lifecycle FAULT) in RUN: `degrade`
(stay in RUN, apply `do`; with `escalate_after_s`, `escalate` (`stop` or `trip`) when a tripped
unit is not back in RUN in time), `stop` (STOPPING, then FAULT) or `trip` (emergency stop, then
FAULT). `default_fault` (default `stop`) applies to sequence units without a rule. The units of a
sequence are those in its roles, step actions and fault rules. The plant side of a trip is
handled by the interlocks: for example the bus-loss interlock stops the converter of a tripped
fuel cell in the same step, and the fault rule decides whether the system stays in RUN.

**Roles** ("no illegal role change"). While the machine is not IDLE, the units in the active
sequence's `roles` keep the role family of their mode: balancing (`Vdc`, `Vf`, `droop`) or
following (`P`, `I`). A timeline `mode` event or a supervisor reference command that changes it
is rejected and counted (`kpis.pms.role_rejections`); a sequence action changes the role of a
running unit only with `handover: true` (fallback reactions, for example a DAB taking over the
LVDC voltage after a BESS converter trip).

**Static check.** At build, every sequence is dry-run on the topology from the configured initial
state, assuming each step completes (START with `run_when_ready` gives RUN, START alone READY,
STOP OFF, ties and modes as commanded). After every step the topology must be valid: one valid
balancing set per energised island, several grid-forming units on one AC island only as a droop
set, no passive mesh. A misordered sequence, for example a follower started before the unit
that forms its bus, or a tie action that merges two grid-forming units without droop
(PowerSysSim Sec. 2.3.3), is rejected with the sequence and step name. At run time the
permissives, the tie close check and the bus-loss interlock keep the topology valid between
steps.

**Initial condition** (`pms.initial`, PowerSysSim Sec. 2.1.1): `black_bus` (default; state IDLE)
or `live_bus` with a `sequence` (state RUN; the scenario configures the running plant).

**Outputs.** Channels `pms.state` (code above), `pms.sequence` (1, 2, ... in the sorted order of
the sequence names, `kpis.pms.sequence_codes`; 0 none), `pms.step` (1-based index of the active
step in STARTING and STOPPING, else 0), `pms.alarm` (1 while an alarm is latched); all in the
`kpi` log profile. Summary `pms_events` (t, from, to, sequence, part, step, cause; step entries
have cause `enter`) and `kpis.pms` (`final_state`, `alarm`, `alarms`, `timeouts`,
`role_rejections`).

**L1 voltage guards** (deviation No. 18). D4.2 states the guards as voltage windows, for example
|v_lvdc - 800 V| <= dV. At L1 bus voltages are the setpoints of the balancing units, so a window
reduces to "bus energised and setpoint inside the window" (`bus` guard); the pre-charge and the
voltage ramp of the unit that forms the bus are represented by its lifecycle timer
`precharge_s`. A setpoint outside the window (`tests/fixtures/scenarios/systems/sst_gfm_timeout.yaml`: DAB at 0.9 pu)
gives a timeout.

**Hybrid-system view.** The PMS and the plant form a hybrid dynamical system in the sense of
Reddy, Skjetne and Papageorgiou (2023): between PMS ticks the plant flows (continuous states
such as SoC and fuel; at L1 a sequence of balanced operating points), and the state machine,
the interlocks and the trips are jumps of the discrete state (machine state, step, unit
lifecycle states, ties, modes). The guards of a step are the jump set of its transition, and the
lifecycle windows and limits of the units bound the flow set. Thorat and Skjetne (2017) state
the same structure for load-dependent genset start/stop, H = (C, F, D, G) with timers as flow
states, jump sets built from the start and stop conditions and timer-reset jumps
(`genset_pms.md`); the step guards and timeouts here are jump sets of that form.

### Generic scenarios

| Scenario | Content |
|---|---|
| `tests/fixtures/scenarios/systems/sst_gfm_start_stop.yaml` | D4.2 Table 2: GFM start (PRECHECK, BESS_ON, FC_ARMED, DAB_ON, AFE_ON), RUN with loads and an FC request, stop (STOP_RECEIVED, AFE_OFF, DAB_OFF, FC_LEG_OFF, LVDC_OFF); LVDC hub in two sections joined by the EBL tie |
| `tests/fixtures/scenarios/systems/sst_gfl_start_stop.yaml` | D4.2 Table 3 with a genset-formed MVAC grid (live bus); stop sequence corrected (deviation No. 17) |
| `tests/fixtures/scenarios/systems/sst_gfm_timeout.yaml` | MVDC setpoint outside the DAB_ON window: TIMEOUT, safe state, FAULT, reset; a hotel load outside the sequence keeps its demand after the stop sequence removes the LVDC supply (unserved 20 kW from 61 s) |
| `tests/fixtures/scenarios/subsystems/fc_chain_start.yaml` | FC chain (option A) started by a sequence, reference ramp, stack trip degraded and escalated |

Timers and timeouts in these scenarios are synthetic illustrative values.


## Plant operations

Every plant command of the timeline and of the PMS passes `PlantOps.apply(action, t, source)`.
Actions are the timeline events without `at_s`: `mode` (optional regulated `port`),
`reference`, `current_reference`, `lifecycle`, `tie`, `tap`, `derate`. Each call returns an
event-log entry with `source` (`timeline`, `interlock:<rule>`, `interlock:bus_loss`) and
`accepted`; a rejected command carries a `reason`, is counted (`kpis.pms.rejected_commands`)
and does not stop the run.

Checks:

- **Lifecycle legality** of the unit (`unit_contract.md`, lifecycle table).
- **Start permissives** (D4.2 Sec. 5.2.1: DC-Hub/EBL permissives, SoC and temperature windows,
  BoP readiness). A START or RUN command to a unit listed in `pms.permissives` is accepted only
  if all of its guards hold.
- **Tie close** (PowerSysSim Sec. 2.3.3, bus-tie breaker). If both sides are energised by a
  balancing unit, their voltage and frequency setpoints must agree within the tie's
  `sync_dv_pu` and `sync_df_pu` (the InSynch condition at L1, where bus voltages are the
  setpoints). The defaults, 0.1 pu and 0.004 pu, are illustrative values, not taken from a
  standard or class rule; they are configurable per tie. A dead side is energised by the
  close (dead-bus closing). The close is also rejected if the merged island would have no valid
  balancing set, for example two balancing units without distinct priorities or a droop law.
  A tie action therefore never stops a run with a topology error.

## Guards

A guard reads the plant when the PMS acts in a step: lifecycle and tie states as they are after
the step's timeline events, the energised state and setpoints of the buses from the present
topology, and the channels of the last committed step.

| Guard | Holds when |
|---|---|
| `state {unit or units, in}` | the lifecycle state of the unit (of every unit) is in `in` |
| `tie {name, closed}` | the tie is closed (open) |
| `bus {name, energised, v_pu, f_pu, tol_pu}` | the bus is energised by a running balancing unit (or dead, with `energised: false`); with `v_pu` or `f_pu`, \|v_bus - v_pu\| <= tol_pu and \|f_bus - f_pu\| <= tol_pu |
| `signal {channel, min, max}` | min <= channel <= max on the last committed step (false before the first step) |

At L1 the bus voltage is the setpoint of its balancing unit, so the D4.2 voltage windows
(\|v_lvdc - 800 V\| <= dV, \|v_mvdc - 5 kV\| <= dV) reduce to "energised and setpoint inside
the window"; the voltage ramp of a forming unit is represented by its precharge timer
(deviation No. 18). Signal guards use per-unit channels where
D4.2 states per-unit guards (for example `unit.<u>.<port>.p_pu`, `unit.<battery>.soc`).

## Interlocks

Checked at every plant step, after the timeline (and the state machine) and before the
supervisor.

**Rule interlocks** (`pms.interlocks`). A rule has guards `when` (all must hold), a delay
`delay_s` and actions `do`. The delay starts at t_0, the time at which the condition first
holds; the actions are applied once at the first step t with t - t_0 >= delay_s, and the rule
re-arms when a guard no longer holds.

Detection lag. Signal guards read the last committed row, so a signal condition of the step at
t is observed one step later, at t + dt. For a rule with a signal guard, t_0 is the time stamp
of the committed row in which the condition first holds, so the configured delay is kept
exactly and only the detection is late by one step: with dt = 1 s, a condition from 2 s with a
3 s delay fires at 5 s, and with delay 0 at 3 s. State, tie and bus guards read the present
state, so their t_0 is the step at which they are observed (no lag). Examples:

- trip cascade: `state {unit: X, in: [FAULT]}`, delay 0, `lifecycle TRIP` of unit Y in the same
  step (a hardwired trip signal);
- protection with a delay (PowerSysSim Sec. 2.2.6 safety functions): reverse power,
  `signal {channel: unit.afe.dc.p_pu, min: 0.05}` for 3 s, then `lifecycle TRIP` with the code
  `reverse_power` (`tests/integration/test_pms_interlocks.py`: condition from 2 s, trip at
  5 s).

**Bus-loss interlock** (`pms.bus_loss`: `action` `stop` default, `trip` or `off`, and
`include_consumers` default false; the shorthand `bus_loss: stop` sets the action; active also
without a `pms` block). If an energised island lost its last balancing unit since the previous
step, its running sources, converters and storage units are stopped (`stop`) or tripped (`trip`,
code `bus_loss:<bus>`), repeated until no such island is left. At L1 this stands for the undervoltage protection of the units on a
collapsing bus. Examples: a fuel-cell trip stops its converter in the same step (option A; the
WP3 scenarios used a second event); an AFE trip stops the units of the DC bus it held. Islands
that had no balancing unit before (a configuration error at step 0) are left to the topology
check, and `off` keeps the topology error.

**Loads on a lost bus (default).** Consumers (category consumer) are not stopped by the
bus-loss interlock or by the emergency stop of a sequence. A load whose bus loses its supply
keeps its demand; the bus is then a dead island energised by its loads only, and the balance
books their demand as unserved power (island slack equal to the port sum, `network_balance.md`).
This is the blackout KPI of D4.2 (unserved energy and its duration). The engine accepts such an
island if its bus was energised earlier in the run; an island that never had a balancing unit
stays a configuration error. `include_consumers: true` (on `pms.bus_loss` and on a sequence's
`emergency_stop`) stops the consumers too, for cases that model load-shedding breakers. Units
named in a sequence step, loads included, are always commanded as written.

## Derated operation

`derate {unit, factor}` (Reddy, Skjetne and Papageorgiou 2023: derating factor q = available
capacity / rated capacity, q = 0 disconnection, q = 1 normal operation) limits the unit's output
window to q times its static window (the capability without ramp limits) until changed. Physical
bounds that exclude zero (for example a fuel-cell minimum load) are kept.

## Verification

`tests/integration/test_pms_fsm.py` (ordered start and stop, actions once per entry, timeout
with `stop` and `trip`, fault rules `degrade`, `stop`, `trip` and escalation, static check of a
misordered sequence and of a tie merging two grid-forming units, role lock against timeline,
supervisor and sequence actions, live bus, commands in the wrong state, reference ramp, schema),
`tests/system/test_wp4_scenarios.py` (generic GFM and GFL sequences in the D4.2 order, balanced
at every step; timeout to FAULT with every unit off; FC chain start, degrade and escalation),
`tests/integration/test_pms_interlocks.py` (permissives on a bus and on a signal, reverse-power
protection with delay, trip cascade, bus loss with `trip` and `off`, derating with take-over,
tie close: synchronism, merged balancing set, dead bus; supervisor tap),
`tests/integration/test_fc_chain.py` (fuel-cell trip with one event equals the two-event result
exactly; start from OFF), `tests/unit/test_schema.py`.

## References

- STEESMAT D4.2, Sec. 5.2 (Tables 2 and 3, GFM and GFL start/stop) and 5.2.1 (states, guards,
  interlocks, fault handling).
- R. Skjetne, "Power system simulator design", technical report Rev. E, NTNU IMT, 9 Oct 2025:
  Sec. 2.1.1 (initial conditions, black bus and live bus), Sec. 2.2.6 (generator breaker, safety
  functions such as reverse-power trip), Sec. 2.3.3 (bus-tie breakers, InSynch).
- L. Thorat, R. Skjetne, "Load-dependent start-stop of gensets modeled as a hybrid dynamical
  system", IFAC-PapersOnLine 50(1) (2017) 9321-9328 (hybrid-system formulation).
- N. P. Reddy, R. Skjetne, D. Papageorgiou, "A decentralized droop-based power management
  system for ship power systems using hybrid dynamical systems framework", OMAE2023-102570
  (fault classes: disconnection and derating).
