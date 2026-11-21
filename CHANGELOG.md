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
  residuals (`docs/modules/network_balance.md`). Not yet used by the scenario runtime.
- Strict scenario schema v1 (`config/schema.py`): unknown keys and non-finite numbers rejected,
  per-type `Params` models from the unit type registry (`core/registry.py`), cross-checks of
  ports, bus kinds, modes, droop laws, ties, timeline, supervisor roles and data files;
  timeline events (mode, reference, lifecycle, tie); logging profile; network build with the
  topology check (`config/build.py`) (`docs/modules/scenario_schema.md`).
- Scenario overlays (`config/overlay.py`): `extends` chains with deep merge; units, buses and
  ties merged by name and removed with `remove: true`.
- v0.1 migration rules and tool (`config/migrate_v01.py`, `tools/migrate_v01.py`); the per-type
  table follows with the ported unit types.

### Changed
- Plant modules moved from `plant_modules/power_*` to
  `plant/{producers,converters,consumers,storage}`; the battery pack is an energy storage device.
- Scenarios reorganised into `scenarios/generic/{units,subsystems,systems}`; `meta.name` equals
  the file name.
- Generic scenario plant parameters: 1000 kVA dry-type transformer losses from EU Regulation
  548/2014, synthetic 1 MWh battery and 1 MW BESS converter, inverter current limit derived
  from its rating (see `data/generic/SOURCES.md`).
- Dependencies: pandas, matplotlib and pyarrow added. Version 0.9.0.dev0.
- Licence changed from GPL-2.0 to GPL-3.0-or-later.

### Removed
- Project-specific data and scenarios (now kept outside the repository).
- Duplicate and superseded scenario variants.

### Fixed
- Circular import when `mcpowersimpy.registry` was imported first (`core/__init__.py` no
  longer re-exports `run_scenario`).
- Stale scenario paths in the tests.
- Unused imports and variables reported by ruff.

### Known issues
Pre-existing in v0.1; planned to be resolved by the WP1 network balance and component work.
- `subsystems/bess_split`: bus residual up to 5.5e-3 pu and 0.006 kWh unserved (strict xfail).
- `subsystems/genset_transformer_afe_dab`: LVDC residual 0.44 pu and 0.244 kWh unserved
  (strict xfail).
- `systems/hybrid_bess_support`: battery and converter setpoint channels are missing from the
  log after t = 6 s.
- `systems/sst_vessel_bess_avg_fuel_duration`: the duration-based average-fuel rule never
  dispatches the BESS with the generic SFOC curve.
- The transformer model refers `r_pu` to 75 °C (fixed in the code); dry-type data at 120 °C are
  converted in the scenario.
- Load-driven tree dispatch cannot represent power circulation, bus ties, parallel paths or
  general bidirectional flow.

## [0.1.0] - 2026-11-06

Version used for the DeWaTra 2026 paper (local tag `v0.1-dewatra`).
