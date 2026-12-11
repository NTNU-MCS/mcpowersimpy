# Scenario schema v1

Modules: `mcpowersimpy.config.schema`, `mcpowersimpy.config.overlay`, `mcpowersimpy.config.build`,
`mcpowersimpy.core.registry`, `mcpowersimpy.config.migrate_v01` (tool: `tools/migrate_v01.py`).

A scenario is a YAML document validated by a strict pydantic v2 schema: unknown keys and
non-finite numbers are rejected at every level, and the parameters of each unit are validated
against the `Params` model of its type. v0.1 documents are not accepted; they are converted once
with `tools/migrate_v01.py`.

## Example

```yaml
schema_version: 1
meta: {name: two_bus_example, description: Source, converter and load}
runtime:
  dt_s: 1.0
  steps: 3600
  seed: 1
  solver: {tol_pu: 1.0e-9, max_iter: 30, slack_tol_pu: 1.0e-8}
buses:
  - {name: MVDC, kind: DC, v_base_v: 1500.0, s_base_va: 1.0e6}
  - {name: LVDC, kind: DC, v_base_v: 800.0, s_base_va: 1.0e6}
ties: []
units:
  - {name: src, type: IdealSource, bus: MVDC, mode: Vdc}
  - name: conv
    type: EtaTwoPort
    ports: {a: MVDC, b: LVDC}
    mode: Vdc
    params: {eta: 0.97}
  - name: hotel
    type: IdealLoad
    bus: LVDC
    shed_priority: 1
    params: {p_w: 150.0e3}
timeline:
  - {at_s: 600.0, action: lifecycle, unit: hotel, command: TRIP, code: BREAKER}
logging: {profile: standard, format: parquet, decimation: 1}
```

The unit types in the example are the ideal test units (`tests/ideal_units.py`). The plant unit
types (`ConstantPowerLoad`, `TimeSeriesLoad`, `PowerSource`, `DcDcConverter`,
`AFEMvacMvdcConverter`, `DABMvdcLvdcConverter`, `LvdcLvacInverter`, `AcTransformer`,
`ACGeneratorSet`, `BatteryPack`, `FuelCell`, `FcLvdcConv`) are documented in their module pages.

## Top level

| Key | Content |
|---|---|
| `schema_version` | required, `1` |
| `meta` | `name`, `description`, `operation_case` |
| `runtime` | `dt_s` (> 0), `steps` (>= 1) or `duration_s` (> 0, a whole number of steps: horizon T = steps dt; both allowed when consistent, an override sets the other to `null`), `seed`, `fidelity` (`L1`), `initialization` (`none`, `steady_state`), `solver` (`tol_pu`, `max_iter`, `slack_tol_pu`) |
| `buses` | at least one bus |
| `ties` | bus tie breakers |
| `units` | plant units |
| `supervisor` | optional PMS/EEMS |
| `timeline` | time-triggered commands |
| `kpi` | settings of the KPI book (`dc_link_tol_pu`, `soc_ref`, `reserve_target_w`, `weights`, `prices`; `docs/modules/kpi_book.md`) |
| `logging` | output profile |
| `verification` | declared outcomes for `mcpowersimpy verify` (WP8): `expected_alarms`, `expected_timeouts`, `expected_unserved_kwh`, `expected_curtailed_kwh` (None: must be zero), `rel_tol` (1e-6), `note`; `docs/modules/verification.md` |

## Buses and ties

Bus: `name`, `kind` (`AC` or `DC`), `v_base_v` and `s_base_va` (> 0), `f_base_hz` (required on AC,
forbidden on DC). `v_base_v` of an AC bus is the line-to-line voltage. Tie: `name`, `bus_a`,
`bus_b` (existing, distinct, same kind), `closed` (default true), `sync_dv_pu` (0.1) and
`sync_df_pu` (0.004): limits of the voltage and frequency setpoint difference for closing the
tie while both sides are energised (WP4, illustrative defaults; `pms_fsm.md`).

## Units

| Key | Default | Meaning |
|---|---|---|
| `name`, `type` | required | unique name; registered type |
| `bus` or `ports` | exactly one | `bus` for single-port types; `ports` maps every declared port to a bus of the same kind |
| `mode` | type default | `P`, `I`, `Vdc`, `Vf`, `droop`, `standby`, `off`, `passive`, as supported by the type |
| `regulated_port` | type default | port regulated in a balancing mode, among the type's `balancing_ports` (`DABMvdcLvdcConverter`: `lv` or `mv`); `Vdc` needs a DC port, `Vf` an AC port (WP4) |
| `lifecycle` | `{initial: RUN}` | `initial` (not PRECHARGE or STOPPING), `precharge_s`, `stopping_s` |
| `balance_priority` | none | integer >= 0; lower balances first in a set of several balancing units |
| `droop` | none | `{k_w, p0_w}`; only in mode `droop`; required there unless the type derives its law from its parameters (`ACGeneratorSet`) |
| `shed_priority` | 0 | integer >= 0; 0 = never shed; higher values are shed first |
| `curtail_priority` | 0 | integer >= 0; 0 = never curtailed; higher values are curtailed first |
| `v_ref_pu`, `f_ref_pu` | 1.0 | setpoint held on the regulated bus when balancing |
| `reference` | zero | initial follower reference `{p_w, q_var}` (q only at an AC reference port; rejected for types that ignore references, and below the type's minimum, see below) |
| `params` | `{}` | validated by the `Params` model of the type |

The category of a unit is not given: it follows from the type in the registry.

Data files in `params` use the `DataFile` type of the `Params` model: the file must exist and is
resolved against the folder of the top-level scenario file, then the repository root; the
validated value is the absolute path.

## Supervisor, timeline, logging

Supervisor (EEMS strategy, `docs/modules/eems_api.md`): `type` (built-in
`RuleBasedPmsEems`, `AverageFuelStrategicLoadingPms`, `SocChargePlan`,
`docs/modules/supervisors.md`, or a plugin of the entry-point group `mcpowersimpy.strategies`),
`every_n_steps` (>= 1; a multiple of `pms.every_n_steps`: the rate contract), `units` (role to
unit), `bus_roles` (role to bus), `config` (settings, validated by the strategy's
`config_model`), `objectives` (weights, SoC targets, reserve, prices), `plan` (`every_s` a
multiple of the EEMS period, `horizon_s` >= `every_s`, `step_s` dividing `horizon_s`), `forecast`
(`kind`: `perfect`, `persistence`, `none`; `sigma_pu`), `observation` (`kpi_window_s`, `latency`
rules `{channels, kind: delay|lag, delay_s|tau_s}`, `noise` rules `{channels, sigma|sigma_pu}`).
Roles must name existing units and buses; latency and noise patterns must match at least one
channel, noise only numeric ones. Data paths may use a data root, `@generic/genset/...` or a
plugin root.

Timeline events (`at_s` >= 0 and not after the end of the run), selected by `action`. An event
applies at the first step with t_k >= `at_s`; events of the same step apply in their order
(`docs/modules/engine.md`):

| `action` | Keys |
|---|---|
| `mode` | `unit`, `mode` (supported by the type), `port` (optional regulated port among the type's `balancing_ports`; kept when omitted) |
| `objectives` | `set`: fields of `supervisor.objectives` that replace the present ones (needs a supervisor; WP5) |
| `reference` | `unit`, `p_w`, `q_var` (q only at an AC reference port). WP7: rejected for a unit type that ignores references (`TimeSeriesLoad`, `StochasticHotelLoad`: demand from the profile) and below the type's minimum (`ConstantPowerLoad`: p_w >= 0); the same check applies to PMS rule and sequence actions |
| `current_reference` | `unit` (a type with mode `I`), `i_a`: current reference of mode `I` in A, with the quantity and sign of the type's `i_set_a` (`DcDcConverter`: control-port current, positive from the bus into the unit; `FcLvdcConv`: i_lvdc, positive into LVDC). The mode is not changed (use a `mode` event) |
| `lifecycle` | `unit`, `command` (`START`, `RUN`, `STOP`, `TRIP`, `RESET`), `code` |
| `tie` | `tie`, `closed` |
| `tap` | `unit` (a type with a tap changer, `AcTransformer`), `tap_index` (clipped to the unit's tap range) |
| `derate` | `unit`, `factor` (0 to 1): derated operation, the output window limited to `factor` times its static window until changed (WP4) |

| `pms` | `command` (`start`, `stop`, `reset`), `sequence` (for `start`): command to the PMS state machine (WP4) |

PMS (`pms`, optional; WP4, `pms_fsm.md`): `permissives` (unit to a list of guards that must hold
before a START or RUN command), `interlocks` (rules: `name`, `when` guards, `delay_s`, `do`
actions), `bus_loss` (`action`: `stop` default, `trip`, `off`; `include_consumers`: false; the
shorthand `bus_loss: trip` sets the action), `every_n_steps` (1), `initial` (`case`:
`black_bus` default or `live_bus`, `sequence`), `sequences` (name to sequence). A sequence has
`roles` (unit to mode), `start` and `stop` (lists of steps: `name`, `do` actions, `wait`
conditions, `timeout_s`), `on_timeout` (`stop` default, `trip`), `faults` (rules: `units`,
`reaction` `degrade`, `stop` or `trip`, `do`, `escalate_after_s`, `escalate`),
`default_fault` (`stop`) and `emergency_stop` (`include_consumers`: false). `gensets` (list of
genset groups, `genset_pms.md`): `name`, `units` (standby order, at most 12, each in one group),
`method` (`start_stop_table` default with `table` rows `n`, `p_high`, `tau_high`,
`p_high_high`, `tau_high_high`, `p_low`, `tau_low`; or `online_set` with `online_set`:
`gamma` 0.8, `redundancy` `none` or `n_minus_1`, `start_delay_s` 10, `stop_delay_s` 60,
`stop_margin` 0.1), `n_min` (1), `sync_s`, `offload_s`, `min_run_s`, `min_off_s` (0). With
sequences, `initial: live_bus` needs a `sequence`; without, it marks a plant configured running. Step actions accept `run_when_ready` (lifecycle), `handover` (mode)
and `ramp_w_per_s` (reference); a `wait` condition is a guard or `dwell_s`. A guard has exactly one of `state`
(`unit` or `units`, `in`: lifecycle states), `tie` (`name`, `closed`), `bus` (`name`,
`energised`, optional `v_pu`, `f_pu`, `tol_pu` 0.05), `signal` (`channel`: a declared channel,
`min`, `max`). Actions are timeline events without `at_s`. Names are checked at validation;
signal channels against the declared channels when the engine is built.

Logging: `profile` (`kpi`, `standard`, `full`), `format` (`parquet`, `csv`), `decimation` (>= 1),
`channels` (additional channel patterns); see `docs/modules/logging.md`.

## Topology check

`config.build.build_network` instantiates the network and runs `Network.check()` for the initial
state: one balancing set per energised island with a defined sharing rule, no passive meshes, no
island joining AC and DC buses (see `docs/modules/network_balance.md`).

## Overlays

A file may extend a base: `extends: <path>` (relative to the file; chains allowed, cycles
rejected).

- Mappings merge recursively, with one exception (WP8): when the base mapping and the overlay
  mapping both have a `type` key and the values differ, the overlay mapping replaces the base
  mapping as a whole, as for a named item that changes `type`. Examples: a `supervisor` with
  another strategy (whose `config` would not merge with the base strategy's), an `efficiency`
  model of another kind. Mappings without a `type` key, or with the same `type`, merge key by
  key as before; the rule does not delete keys of mappings without `type` (there is no general
  replace).
- `units`, `buses` and `ties` merge item by item on `name`: a new name is appended; an existing
  name is deep-merged (a changed `type` replaces the item); `{name: X, remove: true}` deletes X.
  Removing an unknown name, combining `remove` with other keys, or removing and redefining a name
  in the same overlay is an error. `remove` is only valid in a file that extends a base.
- Every other value, including other lists such as `timeline`, replaces the base value.
- The merged document is validated as a whole, so all cross-checks apply after the merge.

## Unit type registry

`core.registry.UnitRegistry` maps a type name to its class and `Params` model. The model must set
`extra="forbid"`. Ports, modes, default mode and category are read from the class. Plant modules
register their types in the default registry `REGISTRY` with `@register_unit(Params)`.

## Migration from v0.1

`tools/migrate_v01.py IN.yaml [-o OUT.yaml] [--validate]` applies the rules of
`config.migrate_v01` and prints notes for every dropped or assumed value:

- `runtime.dt` becomes `dt_s`; `dispatch_max_iter` and `residual_tol_w` are dropped.
- `control.operation_case` moves to `meta`; voltage owners are replaced by modes.
- AC buses get `f_base_hz` from the owner's `f_ref_hz` (else 50 Hz); `nominal_v` is dropped.
- `modules` become `units` through a per-type table (v1 type, port names, role, regulated port,
  parameter drops and renames); `category` and the v0.1 flags `mode`, `running`, `connected` are
  dropped.
- Balancing sets reproduce the v0.1 dispatch order (WP1 decision D2): per island, converters that
  regulate a bus of the island, then converters whose other side hosts storage, then storage, then
  sources. A single candidate balances alone; several get `balance_priority` 1, 2, ...
  Passive units get mode `passive`, all others `P`. The owner's `v_ref_pu` becomes the unit's
  setpoint.

Per-type rules (`V01_TYPE_MAP`): v1 type and port names, parameter drops and renames (for
example `i_in_max_a` to `i_primary_max_a`), the `eta` shortcut and efficiency or SFOC type aliases
to the strict v1 specs, voltage references (`vdc_ref_pu`, `v_lv_ref_pu`, `v_ac_ref_pu`, genset
`v_ref_pu`, `v_set_pu`) to the unit field `v_ref_pu`, and `DCLinkConverter` as a forward-only
`DcDcConverter` (`p_reverse_max_pu: 0`). A v0.1 `manual_setpoint` makes the unit a `P`-mode
follower with the reference `-p_ref_pu * S_base` at its output port. `FcLvdcConv` modes CC and CP
becomes an `I` follower; CP and CV, which followed the v0.1 dispatcher setpoint, are balancing
candidates. `FuelCell` CSV references drop `type: csv`.

Step 5 rules:

- The v0.1 battery charging plan (battery parameters `charge_enable`, `soc_ref`, `charge_via`,
  `k_charge`, `p_charge_max_pu`) becomes a supervisor `SocChargePlan` with the roles `battery`
  and `bess_converter`; an inactive plan is dropped with a note. A plan together with an enabled
  supervisor is an error.
- An enabled supervisor keeps its `type` (the average-fuel modes of v0.1 select
  `AverageFuelStrategicLoadingPms`), its `units` roles and its other keys as `config`. The bus
  roles are derived from the units: `lvdc` is the LV port bus of the `dab` (else the output bus
  of the `bess_converter`), `lvac` the AC bus of an inverter fed from `lvdc`. `enabled` defaults
  to false, as in v0.1.
- The top-level key `controls`, which v0.1 did not read, is dropped with a note.

The tool carries trailing comments of unit parameter lines (`key: value  # comment`) over to the
same, possibly renamed, parameter and starts the file with a header line; other comments are not
carried.

## Scenario files

Scenario files are kept in three places (WP7):

| Folder | Content |
|---|---|
| `scenarios/templates/` | starting points per kind, annotated and runnable on short horizons: `unit`, `subsystem`, `system`, `mission` (shaft trace, PMS sequence, EEMS strategy by registered name), `load_profile.mission.yaml` |
| `scenarios/examples/` | curated, documented cases on the v1 models with public data, one folder per case with a README (catalogue: `scenarios/README.md`) |
| `tests/fixtures/scenarios/{units,subsystems,systems}/` | development scenarios used by the tests (not user-facing) |

A scenario is any `*.yaml` file below these folders except `*.mission.yaml`, which are
specifications for `mcpowersimpy trace` (mission generator, mcsimpy bridge) and are not run as
scenarios. The test tiers and `tools/kpi_snapshot.py` find scenarios with the same rule
(`tests/scenario_discovery.py`); `meta.name` equals the file stem and is unique.

Data paths written as `data/generic/...` resolve against the repository root, so a scenario
keeps working when it moves inside the repository; `extends` is resolved relative to the
overlay file.

The fixture scenarios were migrated in WP1 step 5 from the v0.1 files with
`tools/migrate_v01.py` (the v0.1 files and the v0.1 engine were removed in WP1 step 7). Two files
were edited after migration: `tests/fixtures/scenarios/units/dab_reverse.yaml` (a `PowerSource` in mode `Vdc` on MVDC, which the reverse DAB
in mode `P` does not regulate) and `tests/fixtures/scenarios/subsystems/genset_transformer_afe_dab.yaml` (DAB
`i_lv_max_a` 1300 A and LVDC load 900 kW: the chain of 1 MW units with about 5 % losses cannot
serve 1 MW at LVDC).
