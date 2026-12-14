# EEMS API and plugins

Modules: `mcpowersimpy.control.eems` (`api`, `io`, `runner`, `measurement`, `forecast`,
`plugins`, `strategies`), `mcpowersimpy.core.plugins`. API version 1.0 (`API_VERSION`).

Versioning: the API version changes only when the strategy contract changes, independent of the
simulator version: additions raise the minor version (strategies written for an earlier minor
version run unchanged), breaking changes the major version. A strategy declares the version it
targets (`EemsStrategy.api_version`); a plugin whose major version differs from the core's is
rejected at load.

D4.2 Sec. 6.4 defines the EEMS plugin interface `observe(t)`, `set_objectives(obj)`,
`forecast(h)` and `plan(t, h)` with a timing contract, and Ch. 7 places the EEMS under the PMS:
the PMS keeps authority for protection, breakers and interlocks, the EEMS gives references within
the envelopes enforced by the PMS and the unit controllers. The simulator implements this as a
strategy class that the engine calls at the EEMS rate, an `EemsIO` object on the simulator side,
and entry-point plugins.

## Strategy

```python
from mcpowersimpy.control.eems import EemsStrategy, Plan, RefTrajectory

class MyStrategy(EemsStrategy):
    config_model = MyConfig            # strict pydantic model of supervisor.config (default: none)

    def set_objectives(self, obj):     # at bind and at every `objectives` timeline event
        super().set_objectives(obj)

    def plan(self, t_s, h_s):          # every supervisor.plan.every_s (optional)
        fc = self.io.forecast(h_s)
        return Plan(t_s, fc.t_s[1] - fc.t_s[0], {"bess_converter": RefTrajectory("p_out", ...)})

    def step(self, t_s):               # every supervisor.every_n_steps plant steps
        obs = self.io.observe()
        self.io.refs.p_out("bess_converter", 0.1)
        return {"my_metric": 1.0}      # logged as supervisor.my_metric
```

`PlanFollower` applies the active plan sample-and-hold at each EEMS tick (D4.2 Sec. 6.4: rate
mismatches "via sample-and-hold"). The last value holds after the end of the plan.

## Rate contract

| Rate | Value | Check at load |
|---|---|---|
| Plant step | dt (`runtime.dt_s`) | |
| PMS | T_pms = `pms.every_n_steps` dt (dt without a `pms` block) | |
| EEMS | T_eems = `supervisor.every_n_steps` dt | multiple of T_pms (EEMS at the PMS rate or slower, on PMS ticks) |
| Plan | `supervisor.plan.every_s` | multiple of T_eems; `horizon_s` >= `every_s`; `step_s` divides `horizon_s` |

D4.2 names 0.5 to 2 s for the guidance layer as an example; the simulator does not impose it.
Equal EEMS and PMS rates are allowed (the generic SST vessel cases run both at 1 s).

Order within a plant step (`docs/modules/engine.md`): restore, timeline, PMS (queued EEMS
requests first), interlocks, EEMS (plan when due, then step), commands, topology check, balance,
commit, measurement update and `achieved` values.

## Observation

`io.observe()` returns a frozen `Observation`:

| Field | Content |
|---|---|
| `t_s`, `k`, `age_s` | time and step of the EEMS run; age of the measured data (one step) |
| `buses[b]` | `v_pu`, `v_v`, `f_hz` (AC), `p_in_w` (sum of the power injected into the bus), `i_a` (p_in / V on DC, p_in / (sqrt(3) V) on AC), `energised`, `residual_pu`, `unserved_w`, `base` |
| `units[u]` | `type`, `category`, `state` and `state_label` (lifecycle), `mode`, `role` (`balancing`, `following`, `none`: the GFM/GFL role family), `locked` (role locked by the active PMS sequence), `ports[p]` (`bus`, `p_w`, `q_var`, `i_a`), `p_loss_w`, `flags` (all `flag_*`), `soc`, `soh`, `temp_c`, `k_eol`, `fc_state`, `n_starts` (None where the type has none), `capability[p]` ((p_min_w, p_max_w) of the unit's own window), `margins` (`soc_to_min`, `soc_to_max`, `p_headroom_w` at the output port); `rating_w` (rated active power, static: `rated_power_w()` where the type defines it, the genset PMS rating; else `p_max_w` of the run-record ratings; else None) and `output_port` (the port of `p_out` and `limit`) |
| `pms` | state machine state, sequence, step, alarm; connected gensets of the genset groups |
| `kpis` | `cumulative` and `window` (last `observation.kpi_window_s`): fuel, hydrogen and CO2 mass, prime energy (producer terminal output), unserved and clipped energy |
| `results` | `CommandResult`s since the previous EEMS run |

Measured quantities come from the last committed step (the basis of the PMS guards; D4.2
Sec. 6.3: inputs sampled at t_k) through the measurement layer. Status quantities (state, mode,
role, lock) and the capability are those of the present step. At k = 0 no step is committed:
port powers are 0 and the measured unit fields are None.

## Present-state estimates

Two read-only estimates for the present EEMS run (no state change), addressed by role or unit
name, give what the observation cannot:

| Call | Value | Why the observation does not give it |
|---|---|---|
| `io.soc(role)` | present state of charge (the unit state at the start of the EEMS run, through the measurement layer); None for a unit without a SoC | the observation's `soc` is the last committed step, None at k = 0 |
| `io.transfer(role, port, p_w)` | active power at every port (W, port sign) when the unit carries p_w at `port`, from its loss model at the present operating point | the observation holds measured flows, not the loss model, so a strategy cannot size a reference through a converter |

`SocChargePlan` (`docs/modules/supervisors.md`) uses both.

## References and command results

The first argument of every reference and PMS request is a role of `supervisor.units`; a unit
name that is not a declared role addresses that unit directly (a declared role wins over a
unit of the same name), so strategies configured by unit lists need no role map.

| Call | Command (held until the next EEMS run) |
|---|---|
| `refs.p(role, p_w, port=None)` | mode `P`, port-power reference p_w at the reference port |
| `refs.p_out(role, p_pu)` | mode `P`, deliver p_pu (S_base of the output bus) at the output port |
| `refs.i(role, i_a)` | mode `I`, current reference (types with mode `I`) |
| `refs.v(role, v_pu, f_pu=None)` | balancing setpoint v* (and f* on AC) of a unit in a balancing mode |
| `refs.limit(role, p_max_pu)` | cap of the delivered output power |
| `refs.tap(role, index)` | tap position |

After the run the configured modes, references, setpoints (`v_ref_pu`, `f_ref_pu`), taps and
limits return. At L1 a bus is held at the setpoint of the first unit of its balancing set
(priority order), so v* of a later unit of a priority set has no effect; `achieved` shows the
voltage reached.

Each call returns a `CommandResult(t_s, kind, unit, value, accepted, code, reason, achieved)` at
once. Rejected commands are not applied and are logged in `events` with `source: eems`; accepted
references carry `achieved` after the step: the reference-port power (W) for `p`, the delivered
pu for `p_out`, the regulated bus voltage for `v`, the delivered power (W) for `limit`, the tap
for `tap` (None for `i`). The results reach the strategy again in the next observation.

| Code | Reason |
|---|---|
| `unknown_role` | neither a role of `supervisor.units` nor a unit name |
| `non_finite` | non-finite value |
| `not_running` | unit not in RUN |
| `mode_not_supported` | the type has no mode for the command, or the port is not its reference port |
| `not_balancing` | `v` to a unit not in a balancing mode |
| `role_lock` | `p`, `p_out` or `i` to a unit locked as balancing by the active sequence (WP4 role lock; also counted in `kpis.pms.role_rejections`) |
| `sequence_owned` | `limit`, `tap` or a unit request to a unit of the active sequence |
| `invalid` | other invalid input |

A reference held over several plant steps (EEMS slower than the plant step) passes the role lock
again when the engine applies it; a rejection then is returned as a result with code `role_lock`.

Run KPIs `kpis.eems`: `commands` (issued through `io.refs`; every issued command counts, also one
that a later command of the same unit replaces in the same run), `accepted`, `rejected`,
`pms_requests`, `by_kind` (`p` for `p` and `p_out`, `i`, `v`, `limit`, `tap`, and rejected PMS
requests), `by_reason` (rejection codes).

## PMS requests

`io.pms.sequence(command, name)` (`start` a sequence, `stop`, `reset`) and
`io.pms.unit(role, command)` (`start`, `stop`, `reset`) are queued and executed at the next PMS
tick, before the state machine and the genset PMS, through the PMS:

- sequences: `Sequencer.command` (state checks as for timeline `pms` events);
- a genset of a `pms.gensets` group with `method: eems`: `GensetGroup.request`, the start
  (engine start, synchronisation, breaker close) and stop (offload, breaker open, engine stop)
  procedures of the automatic methods with `n_min`, `min_run_s`, `min_off_s` and one start or
  stop at a time (`docs/modules/genset_pms.md`);
- a genset of a group with an automatic method: rejected (`pms_managed`);
- a unit of the active sequence: rejected (`sequence_owned`);
- any other unit: the lifecycle command through the plant operations with start permissives.

The result is final when executed (`accepted` True or False with the PMS reason, code
`rejected`); before that `accepted` is None.

## Forecast

`io.forecast(h_s, step_s=None)` returns `Forecast(kind, t_s, demand_w, by_unit, prices,
co2_kg_per_kg)` on the grid t_j = t + j step (rounded to 1 ns as the engine time base), j = 0 to
ceil(h / step) - 1; `step_s` defaults to the plan step, else T_eems.

| `supervisor.forecast.kind` | Demand |
|---|---|
| `perfect` (default) | per consumer `Unit.forecast_p_w(t)` (`TimeSeriesLoad`: its profile; `ConstantPowerLoad`: `p_w`; `StochasticHotelLoad`: base and block loads without the coloured noise; others hold their present reference) times its on/off state from the present state and the timeline `mode` and `lifecycle` events on that consumer; bus demand = sum at the reference port, clipped at 0 |
| `persistence` | last observed bus demand held |
| `none` | empty |

`sigma_pu` multiplies each bus value by (1 + sigma_pu e), e ~ N(0, 1), from a generator seeded
by the scenario seed. Reference events are not forecast. Prices come from the objectives, CO2
factors from the genset parameters.

## Fuel models

`io.fuel_model(role, method="hull" | "quadratic", n_grid=..., p_min_w=..., p_max_w=...)`
returns a convex fuel model of a genset built from the plant's own fuel mapping
(`docs/modules/sfoc_convex.md`): `fuel_rate(p_w)`, `sfoc_g_per_kwh(p_w)` and, for the hull,
`segments()` in LP form. The plant keeps its measured SFOC curve. The hull is the model of
record; it under-predicts the fuel by up to its `max_dev_g_per_kwh` (for the Sørensen
variable-speed curve 13.6 g/kWh at 175 kW, about 6 %).

## Objectives

`supervisor.objectives` (and timeline events `{action: objectives, at_s, set: {...}}`, which
replace the given fields): weights `fuel_kg`, `h2_kg`, `co2_kg`, `energy_kwh`,
`fc_degradation`, `bess_degradation`, `unserved_kwh`; targets `soc_ref`, `soc_min`, `soc_max`,
`reserve_w`; prices `fuel_price_per_kg`, `fc_cost`, `bess_cost` (the operating-cost terms of
Reddy et al. 2024: fuel, FC degradation and battery degradation). The core passes them to the
strategy and does not optimise.

## Measurement layer

D4.2 Sec. 3.2 (latencies as pure delays or first-order lags) and Sec. 3.3 (zero-mean additive
sensor noise with configurable variance and seed):

```yaml
supervisor:
  observation:
    kpi_window_s: 60
    latency:
    - {channels: ["unit.*.soc"], kind: delay, delay_s: 2.0}
    - {channels: ["bus.*.demand_w"], kind: lag, tau_s: 5.0}
    noise:
    - {channels: ["unit.*.soc"], sigma: 0.005}
    - {channels: ["bus.*.demand_w"], sigma_pu: 0.02}
```

Signals are the committed-row channels and the synthetic `bus.<b>.demand_w` (the base demand per
bus, `control.interface.bus_demand_w`). A signal takes the first latency rule and the first noise rule that match it.

    pure delay, n = round(delay_s / dt):  y_k = x_(k-n)            (first sample held)
    first-order lag:                      y_k = y_(k-1) + (1 - exp(-dt / tau)) (x_k - y_(k-1)),  y_0 = x_0
    measured value:                       y + e,  e ~ N(0, sigma^2), drawn once per EEMS run

`sigma_pu` uses the S_base of the channel's bus (power channels only). SoC and SoH are clipped to
[0, 1]. Generators: `numpy.random.default_rng([seed, crc32("eems.noise"), rule index])`,
independent of the stochastic load streams. Discrete signals (states, flags, counters, codes) are
rejected as noise targets. Measured signals are logged as `meas.<signal>` (standard profile).

Scope: the EEMS observation and `io.soc`, so every strategy sees the same sensors. PMS guards and
interlocks stay noise-free (the PMS is the protection authority); actuation latency is planned
for v1.1. Without rules every value passes unchanged and runs are bit-identical.

## Notes and limits

- `observe(t)` serves the present EEMS run only; a strategy that needs past observations keeps
  them itself.
- At step 0 nothing is committed: port powers are 0 and the measured unit fields (`soc`, `soh`,
  `temp_c`, `k_eol`, `fc_state`, `n_starts`) are None.
- `capability` is the unit's own window from its parameters and state; network limits (an
  upstream source at its limit, the transfer clip) do not enter it and show in the `achieved`
  value of a command.
- v* moves a bus only when the unit is the first of its island's balancing set (priority order;
  L1 holds the bus at that unit's setpoint); for a later unit the command is accepted and
  `achieved` reports the voltage reached.
- Forecast times are rounded to 1 ns as the engine time base, so a forecast on the plant step
  equals the step times exactly.

## Plugins

External packages extend the simulator through entry points, without changes to the core
(`examples/case_pack_template/`, which also registers an example strategy):

| Group | Entry | Use |
|---|---|---|
| `mcpowersimpy.strategies` | `EemsStrategy` subclass | `supervisor.type` |
| `mcpowersimpy.units` | callable `register(registry)` | unit types for `units[].type` |
| `mcpowersimpy.data_roots` | callable returning a directory | data paths `@<root>/<path>` |

Built-in names (strategies `GensetPeakShaving`, `SocChargePlan`; data root `generic` =
`share/data/generic`) cannot be reused; the same name from two
distributions, a load error and an API major version other than 1 are errors at load that name
the entry point and its distribution. `supervisor.config` is validated by the strategy's
`config_model` at load (D4.2 Sec. 6.4: hooks typed, versioned and validated at load time). All
data roots resolve through `core.resources.data_root`, so the generic data can later be served
as package data without a change in scenario syntax.

## Built-in strategies

`GensetPeakShaving` (WP8, `docs/modules/genset_peak_shaving.md`): configured by unit lists
(groups of watched gensets and the BESS converters they may command), it reads only
`io.observe()` and issues `p_out` references; the PMS keeps sole authority over genset
start/stop, breakers and ties. `SocChargePlan` (`docs/modules/supervisors.md`): charging towards
a SoC reference through a converter, on the present-state estimates. Both are rule-based
baselines; optimised strategies, including strategic loading with genset disconnection
(Miyazaki et al. 2016), are planned as plugins (T4.4, v1.1).

## Verification

`tests/integration/test_eems_api.py` (observation equal to the committed row, every rejection
code, `achieved`, v* hold and restore, objectives event, plan follower, KPI window, load-time
checks), `tests/unit/test_measurement.py` (delay of three steps, lag step response to 1e-12,
noise mean and standard deviation over 10^5 draws, seeds and independence, clipping, errors),
`tests/integration/test_eems_measurement.py` (`SocChargePlan` reads the delayed SoC; no rules
is bit-identical), `tests/integration/test_eems_pms.py` (EEMS sequence commands equal the timeline
commands to the bit; genset start and stop by the EEMS at the hand-derived times; rejections),
`tests/integration/test_forecast.py` (perfect forecast equal to the realised demand with a
timeline switch-off), `tests/unit/test_plugins.py` (fake entry points: strategy with a validated
config, a plain function rejected, clashes, load error, version, unit-type plugin, data roots).

## References

- D4.2 Report on Model System Draft, Sec. 3.2, 3.3, 6.3, 6.4 and Ch. 7.
- N. P. Reddy, R. Skjetne, O. S. Os and D. Papageorgiou, "A comparison of the state-of-the-art
  reinforcement learning algorithms for health-aware energy and emissions management in
  zero-emission ships", IEEE J. Emerg. Sel. Topics Ind. Electron. 5(1): 149-162, 2024
  (operating-cost terms of the objectives).
- S. Najjaran and R. Skjetne, "Nested optimal energy scheduling and power allocation for
  zero-emission high-speed passenger vessels", Ocean Eng. 322: 120223, 2025; "Multi-horizon
  model predictive control for energy management in zero-emission high-speed passenger
  vessels", J. Phys.: Conf. Ser. 2867: 012007, 2024 (planning with forecasts over a horizon,
  the use case of `plan(t, h)`).
