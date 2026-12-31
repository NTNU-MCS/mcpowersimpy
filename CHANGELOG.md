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
- Scenarios as data (strict schema v1, overlays with root-qualified `extends`); provided examples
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
terminal and the SoC basis and is independent of the order of its units; all provided examples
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
mapping keys, a sourced OCV curve for the generic battery, calendar aging of the battery (the SoH
law is a cycle aging model), strategic loading with genset disconnection and optimized EEMS
strategies (STEESMAT T4.4). Validation against measurements (D4.2 Ch. 8: component, subsystem and
system validation) is planned after the Energy House tests.

## Development history

Version 1.0 was developed in STEESMAT T4.3 after the paper version 0.1.0, in consecutive stages:
repository and tooling; the core (unit contract, loss closure, lifecycle, L1 network balance,
multi-rate time base, columnar logging, strict scenario schema); the component models of D4.2
Ch. 4 with public generic data; the fuel-cell branch; the PMS state machine and the genset PMS;
the EEMS API, the KPI book and the command line; the load interface with trace import and the
offline mcsimpy bridge; templates, provided examples and the scale-up exemplar; verification
(D4.2 Ch. 8 verdicts, fit evidence, time-step study, generic EEMS); and the release (packaged
data and examples, case packs, constraints files, calibration notebook). Each stage kept the KPIs
of the generic scenarios unchanged or reported every change by its cause.

## [0.1.0] - 2026-11-06

Version of the DeWaTra 2026 paper; not published in this repository.
