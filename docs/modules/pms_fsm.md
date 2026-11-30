# Power management: plant operations, guards and interlocks

Modules: `mcpowersimpy.control.pms.plant_ops`, `control.pms.guards`, `control.pms.interlocks`.
Scenario block `pms` (`scenario_schema.md`). The start/stop state machine of D4.2 Sec. 5.2.1 is
planned to be added to this page with its implementation (WP4).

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
(deviation No. 18, planned with the state machine). Signal guards use per-unit channels where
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

**Bus-loss interlock** (`pms.bus_loss`: `stop` default, `trip`, `off`; active also without a
`pms` block). If an energised island lost its last balancing unit since the previous step, its
running units are stopped (`stop`) or tripped (`trip`, code `bus_loss:<bus>`), repeated until no
such island is left. At L1 this stands for the undervoltage protection of the units on a
collapsing bus. Examples: a fuel-cell trip stops its converter in the same step (option A; the
WP3 scenarios used a second event); an AFE trip stops the units of the DC bus it held. Islands
that had no balancing unit before (a configuration error at step 0) are left to the topology
check, and `off` keeps the topology error.

## Derated operation

`derate {unit, factor}` (Reddy, Skjetne and Papageorgiou 2023: derating factor q = available
capacity / rated capacity, q = 0 disconnection, q = 1 normal operation) limits the unit's output
window to q times its static window (the capability without ramp limits) until changed. Physical
bounds that exclude zero (for example a fuel-cell minimum load) are kept.

## Verification

`tests/integration/test_pms_interlocks.py` (permissives on a bus and on a signal, reverse-power
protection with delay, trip cascade, bus loss with `trip` and `off`, derating with take-over,
tie close: synchronism, merged balancing set, dead bus; supervisor tap),
`tests/integration/test_fc_chain.py` (fuel-cell trip with one event equals the two-event result
exactly; start from OFF), `tests/unit/test_schema.py`.

## References

- STEESMAT D4.2, Sec. 5.2 and 5.2.1 (guards, interlocks, fault handling).
- R. Skjetne, "Power system simulator design", technical report Rev. E, NTNU IMT, 9 Oct 2025:
  Sec. 2.2.6 (generator breaker, safety functions such as reverse-power trip), Sec. 2.3.3
  (bus-tie breakers, InSynch).
- N. P. Reddy, R. Skjetne, D. Papageorgiou, "A decentralized droop-based power management
  system for ship power systems using hybrid dynamical systems framework", OMAE2023-102570
  (fault classes: disconnection and derating).
