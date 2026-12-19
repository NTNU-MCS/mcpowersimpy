# Changelog

All notable changes to this project are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are numbered major.minor. All
1.x releases keep the interfaces listed under "Interfaces kept stable in 1.x"; a minor release adds
features and fixes without breaking them.

## [1.0] - 2026-12-31

First public release: a generic, transparent, system-level simulator of hybrid ship power
systems, the public simulation library of STEESMAT deliverable D4.4 (specification: D4.2 "Report
on Model System Draft"; deviations in `docs/d42_deviations.md`).

### Scope

- Unit contract with port powers (positive from the bus into the unit), loss closure with the
  internal source power, lifecycle and control modes; mode-based L1 network balance with routing,
  ties, loops, priority shedding and curtailment; multi-rate time base.
- Component models (D4.2 Ch. 4): AFE, DAB, LV inverter, DC/DC and fuel-cell converters,
  transformer with tap, genset with droop and isochronous sharing and SFOC, battery (ECM, C-rate
  envelope, thermal state, SoH law), fuel cell and fuel-cell system, loads with drive chains and
  trace import; loss models as quadratic fits or tables with the +-0.3 % fit report.
- PMS (D4.2 Ch. 5): start/stop sequences as scenario data, permissives, interlocks, timeouts and
  fault handling, genset start/stop by load.
- EEMS (D4.2 Ch. 6 and 7): typed and versioned EEMS API 1.0 for plugins (observation, forecast,
  plan, references with command results, PMS requests, rate contract, measurement noise and
  latency); built-in rule-based baselines `GensetPeakShaving` and `SocChargePlan`.
- KPI book, paired-run comparison, sweeps, reports and the D4.2 Ch. 8 verdicts
  (`mcpowersimpy run | report | verify | compare | sweep | trace | reports | snapshot | examples`).
- Scenarios as data (strict schema v1, overlays with root-qualified `extends`); curated examples
  (generic SST vessel without and with EEMS, conventional AC baseline, SST GFM/GFL sequences,
  R/V Gunnerus transit, two-sided scale-up exemplar) and templates, shipped with the package
  (data root `@mcpowersimpy/`); generic data with provenance (`@generic/`, `SOURCES.md`).
- Case packs: project data and scenarios in separate packages through data roots
  (`docs/case_packs.md`, template `examples/case_pack_template/`).

### Interfaces kept stable in 1.x

Scenario schema v1, the EEMS API 1.0 (additions raise the minor version, independent of the
simulator version), the plugin entry-point groups, the command line, the data roots, the fit
evidence schema 1 and the KPI snapshot format 1.

### Verification

Every example and template passes `mcpowersimpy verify` (D4.2 Ch. 8 items 1 to 6;
`docs/verification/examples.md`); every generic scenario closes its energy balance on the
terminal and the SoC basis and is independent of the order of its units; all curated examples
lie within the time-step study bounds (`docs/verification/dt_study.md`); the generic rule-based
EEMS is assessed by paired runs (`docs/verification/generic_eems.md`); the calibration notebook
(`notebooks/calibration.ipynb`) reproduces the loss fits and their fit evidence from the generic
data. CI runs the test suite on
Linux and Windows with Python 3.10 and 3.12 and the library versions of `constraints/`, verifies
every example from the installed wheel and regenerates the KPI reports.

### Known limitations (planned for v1.1 or later)

Online co-simulation with a hydrodynamic model (offline traces are supported), L2 dynamics
(genset swing equation, DC-link voltage), thruster allocation and DP power, actuation latency,
per-island Newton convergence, DC droop for parallel DC/DC converters, overlay deletion of
mapping keys, a sourced OCV curve for the generic battery, strategic loading with genset
disconnection and optimised EEMS strategies (STEESMAT T4.4). Validation against measurements
(D4.2 Ch. 8: component, subsystem and system validation) is planned after the Energy House tests.

## Development summaries (WP0 to WP9)

WP9 (cleanup and release): the DeWaTra v0.1 paper material is removed (legacy supervisors,
average-fuel strategic loading, v0.1 migration, the C1 to C3 examples); the generic SST vessel
example comes in two variants, `sst_vessel` and `sst_vessel_eems`, with KPIs identical to their
predecessors; the EEMS API is released as 1.0 with present-state estimates (`io.soc`,
`io.transfer`); test-only data moved to `tests/fixtures/data/`; examples, templates, generic data
and verification records ship in the wheel with the data roots `@mcpowersimpy/` and `@generic/`
and root-qualified `extends`; the commands `reports`, `snapshot` and `examples`; the case-pack
template; a CI job that verifies every example from the installed wheel; the constraints files of
the tested library versions; `verify --fit-evidence` adds to the packaged evidence; release
records (CITATION, CONTRIBUTING, user guide, docs index, EU acknowledgement); the calibration
notebook; a release workflow that checks the tag against the package version and the
distribution built from the tag; the genset examples
and templates declare `fuel: diesel` instead of an equal CO2 factor (fuel energy now reported;
fuel mass and CO2 unchanged; SST vessel regression reference re-captured for the scenario hash).
KPIs: unchanged except the mission template (a recharge shown on purpose) and the fuel-energy
keys above; the move to the library versions of the constraints files changed no KPI, event or
verdict of the generic scenarios.

WP8 (verification) is complete: a generic rule-based EEMS (`GensetPeakShaving`) configured by unit
lists runs unchanged on the SST vessel and on both sides of the scale-up exemplar (D4.2 Ch. 7;
a baseline, not a fuel-saving strategy: `docs/verification/generic_eems.md`); the genset
PMS offloads by a ramp; the battery books its charge-efficiency loss; every generic scenario
closes its energy balance on the terminal and the SoC basis and gives the same results under
any order of its units list (canonical unit order); `mcpowersimpy verify` forms the D4.2 Ch. 8
verdicts per item with fit evidence (item 4) and a time-step study (item 5), and a CI recipe
regenerates the KPI reports of the curated examples (D4.2 Conclusion); the KPI book separates
blackouts of dead islands from saturated islands. Acceptance: every example and template
verified (`docs/verification/examples.md`), closure and permutation tests over all
generic scenarios, all curated examples within the dt-study bounds
(`docs/verification/dt_study.md`), compare and sweep in the fast tier, local case pack verified. Every KPI change is reported by cause in its commit. Deviation No. 27 added
(`docs/d42_deviations.md`); case-pack repository design note `docs/case_packs.md`.

WP7 (scenario packs) is complete: the scenarios are split into annotated templates, curated
examples and test fixtures with one discovery rule; the generic examples (SST vessel, conventional
AC baseline, SST GFM/GFL sequences) run on the v1 models with public data, with one deliberate
re-capture of the regression reference (AFE efficiency: proxy from Ghimire 2022 diode-rectifier
data); new model hooks (generator loss and its run record, efficiency `rating_w` and
`quadratic_loss_pu`, the `BatteryPack` ECM law, load references); a two-sided scale-up exemplar
(base, split, degraded with a BESS ride-through) with every rating sourced or a stated sizing
rule. Acceptance: every example and template passes `verify_run` (D4.2 Ch. 8 list plus terminal
energy closure within 1e-8, largest 1.02e-9); the fixtures and the R/V Gunnerus example keep
every KPI at relative tolerance 0. Project case packs stay outside the repository and are verified by the
same checks when present.

WP6 (load interface, offline coupling per D4.2 Sec. 4.7 and 6.5) is complete: trace import of
electrical power, shaft power or shaft torque and speed (CSV or Parquet, ISO-8601 times, exact
step means) through an invertible multi-stage drive chain, one load per propulsor; the trace
format with its sidecar and writer; a segmented mission generator after Najjaran and Skjetne
(2025); an offline mcsimpy bridge (R/V Gunnerus 3-DOF with speed and heading control) with one
committed trace and its scenario; `runtime.duration_s`. Acceptance: the committed mcsimpy trace
imported and run, shaft and terminal energies through the inverter and motor equal to the trace
and to an independent calculation to 1e-12 (`tests/system/test_mcsimpy_trace.py`), and the trace
regenerated from its sidecar to 1e-9 where mcsimpy is installed. All KPIs of the earlier generic
scenarios are unchanged (relative tolerance 0). Online co-simulation is planned for v1.1.
Deviations Nos. 24 to 26 added (`docs/d42_deviations.md`).

WP5 (EEMS API, KPI book, report per D4.2 Ch. 6 to 8 and Sec. 3.2 to 3.4) is complete: a typed,
versioned EEMS API (observation, forecast, plan, references with command results, PMS requests
subject to permissives and the role lock, rate contract), measurement noise and latency, plugins
through entry points (strategies, unit types, data roots), the baselines as strategies with
bit-identical results; the KPI book in every run summary with fuel and emission data (IMO
MEPC.364(79)) and convex fuel models; the run record with bus bases, unit ratings and the
state-machine log; the `mcpowersimpy` command with `run`, `report`, `compare` and `sweep`, and the
report rebuilt on the KPI book. Acceptance: the paired-run KPI table regenerated from the command
line equals the in-memory gains bit for bit;
all earlier KPIs of the generic scenarios are unchanged (compared at relative tolerance 0 with
`tools/kpi_snapshot.py`). Deviations Nos. 19 to 23 added (`docs/d42_deviations.md`).

WP4 (PMS and FSM per D4.2 Sec. 5.2 and 5.2.1) is complete: transfer clip of follower references
in the network balance and dead islands without residue; AFE grid-forming (`Vf`, `droop`) and
the regulated-port choice (DAB holding MVDC); PMS plant operations with start permissives, tie
close check, rule interlocks with delays, the bus-loss interlock (loads keep their demand as
unserved power) and derating; FC chain start-up from OFF; supervisor tap command; the PMS state
machine with start/stop sequences as scenario data (timeouts to a safe state, fault rules, role
lock, static check), generic GFM and GFL sequences after D4.2 Tables 2 and 3; and the genset PMS
(start/stop table after Thorat and Skjetne 2017, online set after Thorat, Skjetne and Osen 2021).
Acceptance: ordered transitions in the D4.2 order, balanced at every step; timeout to the safe
state, then FAULT; static and run-time rejection of illegal role changes; FC trip handled with one
event (equal to the two-event result); the regression snapshot and the golden reference
values are unchanged. Deviations Nos. 15 to 18 added (`docs/d42_deviations.md`).

WP3 (fuel-cell branch per D4.2 Sec. 4.3.2 and 4.4) is complete: current-reference command for
mode `I`, `FuelCell` rework (PR/CR modes, D4.2 states, BoP current, hydrogen flow, voltage-decay
and hours-at-load degradation, rating check), `FcLvdcConv` minimum draw and network checks,
`FuelCellSystem` (option B), public generic fuel-cell data and scenarios. Acceptance:
hand-calculation tests, H2 consistency within 1e-6, option A equal to option B with the same
converter model within 1e-9, minimum load in option A without a solver error, FC trip with the
BESS on LVDC balanced with no power into the stack; the regression snapshot and the golden
reference values are unchanged (`eta_net` now a fraction). Deviations Nos. 12 to 14 added
(`docs/d42_deviations.md`).

WP2 (component models per D4.2 Ch. 4 and generic data with provenance) is complete: converter
loss models and fits, AFE, DAB, inverter, DC hub and FC converter extensions, battery envelope,
thermal state and SoH law, transformer tap, genset L1 load sharing, drive efficiency, stochastic
hotel load, public generic datasets and the loss-fit report. Acceptance: hand-calculation tests
per unit, efficiency within +-0.3 % absolute at every supplied point with the model of record
(`docs/verification/fit_report.md`), no NaN/Inf, limit flags; the regression snapshot and the
golden reference values are unchanged. Deviations Nos. 2 to 4 adopted, Nos. 7 to 11 added
(`docs/d42_deviations.md`).

WP1 (core architecture): the v1 engine with the unit contract, loss closure, lifecycle, L1
mode-based network balance, multi-rate time base, columnar logging and the strict scenario schema
with overlays replaced the v0.1 engine. Acceptance: radial, tie and loop networks balance to
< 1e-6 pu, loss closure per unit, the schema rejects invalid configurations, and the v1 engine
reproduced the v0.1 results of the SST vessel cases within 1.1e-5.

WP0 (repository and tooling): project data moved out of the repository, plant modules grouped by
category, the test tiers, packaging and the GPL-3.0-or-later licence, and CI on Linux and Windows.

## [0.1.0] - 2026-11-06

Version of the DeWaTra 2026 paper; not published in this repository.
