# Changelog

All notable changes to this project are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased] - 0.9.0.dev0

### Added
- Test hierarchy `tests/{unit,integration,system,regression}` with shared run checks: finite
  channels, bus residual <= 1e-3 pu, non-negative unit losses, no unserved energy.
- Regression of the generic SST vessel (DeWaTra type) cases C1 to C3 against fixed KPIs
  (`tests/regression/reference/sst_vessel_v0_1.json`, captured on the v0.1 engine).
- Generic scenarios `scenarios/generic/systems/sst_vessel_c{1,2,3}_*.yaml`.
- `data/generic/SOURCES.md` with the provenance of every generic data file.
- `mcpowersimpy-report` command.
- `.gitattributes` (LF line endings for code and data, so input file hashes are identical on
  all platforms).
- `docs/d42_deviations.md`.
- Unit contract for the v1 engine (`core/contract.py`): typed AC/DC ports, port power positive
  from the bus into the unit, loss closure P_loss = sum of port powers + P_int >= 0 with the
  internal electrical source power P_int (logged as `P_int_W`), control modes, follower
  references, capabilities with reactive-power, apparent-power and current limits, status flags,
  shedding, curtailment and balancing priorities, droop law (`docs/modules/unit_contract.md`).
- Unit lifecycle state machine (`core/lifecycle.py`): OFF, PRECHARGE, READY, RUN, STOPPING,
  FAULT (latched until RESET), timers and event log.
- L1 network topology and balance solver (`core/network.py`, `core/solver.py`): nodes from closed
  ties, islands over passive two-ports, balancing sets with single, priority or droop sharing,
  bus voltage held at the balancing setpoint, Newton solution with warm start, priority load
  shedding and surplus curtailment, unserved and curtailed power, tie flows and per-bus
  residuals (`docs/modules/network_balance.md`).
- Strict scenario schema v1 (`config/schema.py`): unknown keys and non-finite numbers rejected,
  per-type `Params` models from the unit type registry (`core/registry.py`), cross-checks of
  ports, bus kinds, modes, droop laws, ties, timeline, supervisor roles and data files;
  timeline events (mode, reference, lifecycle, tie); logging profile; network build with the
  topology check (`config/build.py`) (`docs/modules/scenario_schema.md`).
- Scenario overlays (`config/overlay.py`): `extends` chains with deep merge; units, buses and
  ties merged by name and removed with `remove: true`.
- v0.1 migration rules and tool (`config/migrate_v01.py`, `tools/migrate_v01.py`) with the
  per-type table of all plant units.
- Plant units on the v1 contract with strict `Params` models and module pages
  (`docs/modules/<unit>.md`): `ConstantPowerLoad`, `TimeSeriesLoad`, `PowerSource`,
  `DcDcConverter` (efficiency axis selectable by port and quantity), `AFEMvacMvdcConverter`,
  `DABMvdcLvdcConverter`, `LvdcLvacInverter`, `AcTransformer` (passive), `ACGeneratorSet`,
  `BatteryPack`, `FuelCell`, `FcLvdcConv`; strict efficiency and SFOC curve specs; bus-following
  ports (kind from the bus). Contract test suite over the registry and golden tests against the
  v0.1 classes.
- v1 engine (`core/engine.py`, `core/timebase.py`, `docs/modules/engine.md`): fixed-step
  timebase with multi-rate supervisor and time-ordered timeline events (mode, reference,
  lifecycle, tie), commands held until the next supervisor run, topology check per step, L1
  balance, commit; run KPIs (unserved and curtailed energy, residuals, solver convergence, unit
  flow problems). Command line option `--engine auto|v1|v0.1` (`auto` selects by
  `schema_version`). Opt-in `runtime.initialization: steady_state`: step 0 is solved without
  ramp limits, so units start at the operating point of the first step (default `none`
  unchanged).
- Supervisor interface (`control/interface.py`, `docs/modules/supervisors.md`): read-only view
  with unit and bus roles, commands `limit_output`, `follow_output`, `follow`; commanded port
  limits in the unit contract (`Unit.set_limit`, `limited_capability`). Supervisor type
  `SocChargePlan` and the charge command (`control/charging.py`).
- Routing in the network balance: a deficit (surplus) of an island first reduces the balancing
  units of other islands that draw from (feed into) it, so that their islands' other balancing
  units take over, before loads are shed.
- Tests: engine and charging integration tests, parity tests of the v1 and v0.1 engines on the
  generic scenarios, migration consistency of the generic scenarios.

### Changed
- Plant modules moved from `plant_modules/power_*` to
  `plant/{producers,converters,consumers,storage}`; the battery pack is an energy storage device.
- The v0.1 plant classes moved to `mcpowersimpy.legacy.plant` (used by the v0.1 engine until it
  is removed); `plant/` holds the v1 units.
- Generic scenarios migrated to schema v1 in place (`scenarios/generic`); the v0.1 files moved to
  `scenarios/legacy_v01/generic` for the v0.1 engine and the parity and reference checks (removed
  in WP1 step 7). `units/dab_reverse.yaml` gets a `PowerSource` in mode `Vdc` on MVDC;
  `subsystems/genset_transformer_afe_dab.yaml` gets DAB `i_lv_max_a` 1300 A (was 700 A, 560 kW
  at 800 V) and an LVDC load of 900 kW (was 1 MW, more than the chain of 1 MW units delivers
  after its losses).
- `RuleBasedPmsEems` and `AverageFuelStrategicLoadingPms` issue commands instead of writing unit
  parameters and read bus demand through the bus roles `lvdc` and `lvac` instead of the literal
  bus names; units are addressed by role only (no default unit names). The v0.1 versions moved
  to `mcpowersimpy.legacy.control` for the v0.1 engine.
- Migration (`tools/migrate_v01.py`): v0.1 battery charging plan to supervisor `SocChargePlan`;
  supervisor bus roles derived from the units, `enabled` defaults to false as in v0.1, the v0.1
  average-fuel modes select `AverageFuelStrategicLoadingPms`; top-level `controls` (not read by
  v0.1) dropped; `FcLvdcConv` modes CP and CV are balancing candidates (they followed the v0.1
  dispatcher setpoint); `FuelCell` CSV references drop `type: csv`; trailing comments of unit
  parameter lines are carried over.
- SFOC curve interpolation without numpy per call (same values; the average-fuel strategy
  evaluates it about 10^6 times per 6 h mission).
- `DispatchablePowerSource` is renamed `PowerSource`; `DCLinkConverter` and
  `BidirDCLinkConverter` are merged into `DcDcConverter` (`p_reverse_max_pu: 0` for the former).
- Behaviour changes of the v1 units relative to the v0.1 classes (results may differ):
  - `BatteryPack`: the terminal voltage uses the polarization voltage at the start of the step,
    so the delivered power equals the dispatched power (v0.1 used the updated value and left an
    ESS bus residual of i times the polarization change). P_int = OCV i - P_C with P_C the power
    into the RC capacitor, so P_loss = r0 i^2 + v_p^2 / r_p; P_C is logged as `P_cap_W` and
    OCV i as `P_ocv_W`.
  - `FuelCell`: the stack current follows exactly from the port power (v0.1 used
    P_ref / v_fc(i_prev)); a negative balance-of-plant fit is clipped at 0.
  - `DABMvdcLvdcConverter`: the v0.1 LV voltage PI mode is replaced by mode `Vdc`; at L1 the bus
    is held at its setpoint, so the PI error was always zero.
  - `ACGeneratorSet`: without `enforce_p_min_when_running`, `p_min_pu` no longer raises non-zero
    requests below p_min to p_min (a dead band that a per-step power window cannot express).
  - `AcTransformer` (passive): current limits are reported as violations and not enforced.
- Scenarios reorganised into `scenarios/generic/{units,subsystems,systems}`; `meta.name` equals
  the file name.
- Generic scenario plant parameters: 1000 kVA dry-type transformer losses from EU Regulation
  548/2014, synthetic 1 MWh battery and 1 MW BESS converter, inverter current limit derived
  from its rating (see `data/generic/SOURCES.md`).
- Dependencies: pandas, matplotlib and pyarrow added. Version 0.9.0.dev0.
- Licence changed from GPL-2.0 to GPL-3.0-or-later.

### Removed
- Project-specific data and scenarios (now kept outside the repository).
- `ConstantPowerSource` (unregistered, could not run); `PowerSource` in mode `P` covers it.
- Duplicate and superseded scenario variants.

### Fixed
- `systems/hybrid_bess_support` logs every unit channel at every step on the v1 engine (v0.1
  omitted the battery and converter setpoint channels after t = 6 s).
- `subsystems/bess_split` balances on the v1 engine (routing; v0.1: residual up to 5.5e-3 pu and
  0.006 kWh unserved) and `subsystems/genset_transformer_afe_dab` runs clean with the corrected
  data (v0.1: LVDC residual 0.44 pu, 0.244 kWh unserved); their known-issue entries are removed.
- Case-pack test: scenarios with a physical shortfall are checked for balance and their expected
  unserved energy (listed in the pack's `known_issues.yaml`) instead of being strict xfails.
- Circular import when `mcpowersimpy.registry` was imported first (`core/__init__.py` no
  longer re-exports `run_scenario`).
- Stale scenario paths in the tests.
- Unused imports and variables reported by ruff.

### Known issues
Pre-existing in v0.1.
- `systems/sst_vessel_bess_avg_fuel_duration`: the duration-based average-fuel rule never
  dispatches the BESS with the generic SFOC curve.
- The transformer model refers `r_pu` to 75 °C (fixed in the code); dry-type data at 120 °C are
  converted in the scenario.
- The v0.1 engine (load-driven tree dispatch, still selectable with `--engine v0.1` on v0.1
  files) cannot represent power circulation, bus ties, parallel paths or general bidirectional
  flow; the v1 engine can.

## [0.1.0] - 2026-11-06

Version used for the DeWaTra 2026 paper (local tag `v0.1-dewatra`).
