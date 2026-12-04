# v1 engine

Modules: `mcpowersimpy.core.engine`, `mcpowersimpy.core.timebase`. Command line:
`mcpowersimpy-run SCENARIO.yaml [--out DIR] [--format parquet|csv]`. The v1 engine is the only
engine since WP1 step 7; v0.1 scenario files are converted once with `tools/migrate_v01.py`.

The engine runs a validated schema v1 scenario (`docs/modules/scenario_schema.md`) with the unit
contract (`unit_contract.md`) and the L1 network balance (`network_balance.md`). It follows the
step pattern of D4.2 Sec. 6.3: evaluate, aggregate (solve), commit.

## Time

Fixed step dt: step k runs at t_k = round(k dt, 9), k = 0 .. steps - 1 (`runtime.steps`, or
`runtime.duration_s` / dt; the horizon steps dt is the window of every KPI sum). Step k stands for
the interval [t_k, t_k + dt] (loads with `resample: step_mean` average their trace over it).
Before the first step each unit receives the time base and the buses (`Unit.bind_run`; the
time-series load checks its trace coverage there). The supervisor runs at the
steps with k mod `every_n_steps` = 0. A timeline event with time t_e applies at the first step
with t_k >= t_e - 1e-9 max(1, dt); events of the same step apply in their configured order. The
L2 fast electrical rate is planned for later (ROADMAP "should").

## Initialization

`runtime.initialization: none` (default) starts every unit from its configured initial states
(for example `p_init_pu`, `i_init_a`), so ramp limits apply from step 0. With `steady_state`,
step 0 is solved and committed without ramp limits (`StepContext.ramp_free`, units use
`ramp_dt_s` = infinity for their ramp windows; state integration keeps dt): units start at the
operating point of the first step. Ramps apply from step 1. Start-up sequences and interlocks
are planned for WP4.

## Step

1. **Configured state.** Modes, power and current references, voltage setpoints and taps changed
   by EEMS commands are restored and commanded limits are cleared. Commands never change unit
   parameters.
2. **Timeline.** Due events change the configured state through the PMS plant operations
   (`control.pms.plant_ops`, WP4): `mode` (with an optional regulated `port`), `reference`,
   `current_reference`, `lifecycle` (with start permissives), `tie` (with the synchronism and
   topology check of a close), `tap`, `derate`. Every event-log entry has `source` and
   `accepted`; a rejected command has a `reason` and does not stop the run. An `objectives`
   event passes new objectives to the EEMS strategy (WP5).
3. **PMS state machine** (WP4, `control.pms.sequencer`): on PMS ticks the EEMS requests queued at
   the previous EEMS run come first (WP5, `eems_api.md`); reference ramps of the sequences every
   step; the active sequence step every `pms.every_n_steps` steps (`pms_fsm.md`); the genset
   PMS groups at the same rate when there are no sequences or the machine is in RUN
   (`genset_pms.md`). Then the
   **interlocks** (every step, `control.pms.interlocks`): rule interlocks and the bus-loss
   interlock. Guards read the present states and the last committed step.
4. **EEMS** (if due; WP5, `docs/modules/eems_api.md`): the strategy's `plan` when the plan
   rate is due, then its `step`; it reads `io.observe()` (the last committed step through the
   measurement layer) and issues references and PMS requests, each with a `CommandResult`. The
   commands of its last run are applied on top of the configured state at every step until its
   next run; references to a role-locked balancing unit are rejected. After the commit the
   measurement layer samples the row and accepted references get their `achieved` value.
5. **Topology check.** One balancing set per energised island with a defined sharing rule, no
   passive mesh. A problem stops the run with `TopologyError` naming the time and the island.
6. **Balance.** `BalanceSolver.solve`: bus voltages from the balancing setpoints, port flows,
   routing, shedding, unserved and curtailed power.
7. **Commit.** Each unit advances its states with the solved flows and returns its metrics
   (`Unit.commit`); then the lifecycle timers advance by dt.

## Outputs

`EngineOutputs.summary`: scenario name, engine `v1`, dt, steps, seed, buses, units, data-file
provenance per unit, the timeline event log, the lifecycle events and the run KPIs:

| KPI | Meaning |
|---|---|
| `total_unserved_energy_kwh`, `total_curtailed_energy_kwh` | sum of unserved (curtailed) power times dt |
| `max_unserved_power_w`, `max_curtailed_power_w`, `unserved_duration_s` | maxima and duration (a step counts when an island's unserved power exceeds `slack_tol_pu` times its S_base) |
| `total_clipped_energy_kwh`, `max_clipped_power_w` | reference reduction of transfer followers by the transfer clip (`network_balance.md`) |
| `max_abs_bus_residual_pu`, `max_abs_bus_residual_w` | largest bus residual of the run |
| `nonconverged_steps`, `max_solver_iterations` | solver diagnostics |
| `loss_problem_steps`, `loss_problems` | steps with unit flow problems (`check_port_flows`), first messages |
| `bus` | per bus: unserved energy, largest residual |
| `pms` | `rejected_commands`, `interlocks_fired`, `bus_loss_commands` (WP4); with genset groups `gensets.<group>.{starts, stops}`; with sequences also `final_state`, `alarm`, `alarms`, `timeouts`, `role_rejections`, `sequence_codes` |

`EngineOutputs.timeseries`: an `io.timeseries.TimeSeries` with the channels of the log profile
(`docs/modules/logging.md`), one row per recorded step; the full channel set is

| Channel | Content |
|---|---|
| `unit.<u>.<channel>` | unit metrics (`Unit.channels`: port powers in W and pu, `P_int_W`, `P_loss_W`, unit states) |
| `unit.<u>.flag_limiting` | 1 if the unit is at a limit in the direction of demand |
| `unit.<u>.P_shed_W`, `P_curtailed_W` | for units with `shed_priority` or `curtail_priority` >= 1 |
| `unit.<u>.P_clipped_W` | for units with two or more ports and a mode `P` or `I` (transfer clip) |
| `bus.<b>.v_pu`, `f_pu` (AC) | bus voltage and frequency held at L1 |
| `bus.<b>.p_residual_w`, `p_residual_pu` | bus residual |
| `bus.<b>.unserved_w`, `curtailed_w` | island slack, booked at the island root bus |
| `tie.<t>.p_w` | tie flow, positive from `bus_a` to `bus_b` |
| `supervisor.<metric>` | metrics returned by the supervisor at its runs |
| `system.unserved_power_w`, `curtailed_power_w`, `max_abs_bus_residual_pu` | system totals |
| `solver.iterations`, `solver.converged` | per-step solver diagnostics |

The channels are declared before the run; the command line writes `timeseries.parquet` (or
`.csv`) and the run record `run.json` (`docs/modules/logging.md`).

## Verification

`tests/integration/test_engine.py` (routing, supervisor commands held for one run and restored,
`every_n_steps`, topology error after a command, timeline mode, reference, lifecycle and tie
events, steady-state initialization), `tests/integration/test_current_reference.py` (current
reference by timeline and supervisor, restore), `tests/unit/test_timebase.py`,
`tests/integration/test_charging.py`; all generic scenarios run clean (`tests/unit`,
`tests/integration`, `tests/system`); the regression KPIs of the SST vessel cases C1 to C3
match the v0.1 reference within 0.1 % (`tests/regression/test_sst_vessel.py`). Until WP1 step 7
the parity of the two engines was also checked on all other generic scenarios (within 4e-5).

## References

- STEESMAT D4.2, Sec. 6.3 (module I/O contracts; evaluate, aggregate, commit).
- WP1 decisions D2 (sharing order), D5 (supervisor commands, bus roles), D7 (lifecycle).
