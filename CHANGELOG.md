# Changelog

All notable changes to this project are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased] - 0.9.0.dev0

WP9 (cleanup and release) in progress. The DeWaTra v0.1 paper material is removed from the
package: the SST vessel examples C1 to C3 become one generic SST vessel example in two variants,
`sst_vessel.yaml` (no BESS, no EEMS; the former C1) and `sst_vessel_eems.yaml` (LVDC BESS with
`GensetPeakShaving`; the former C2 plant with the generic EEMS), both with KPIs identical to their
predecessors (relative tolerance 0). `GensetPeakShaving` is the rule-based baseline; the paired
runs are `sst_vessel` vs `sst_vessel_eems` and `scale_up` vs `scale_up_eems`. Strategic loading
with genset disconnection and optimised EEMS strategies are planned as plugins (T4.4, v1.1).

WP8 (verification) is complete: a generic rule-based EEMS (`GensetPeakShaving`) configured by unit
lists runs unchanged on the SST vessel and on both sides of the scale-up exemplar (D4.2 Ch. 7;
a baseline, not a fuel-saving strategy: `docs/verification/wp8_generic_eems.md`); the genset
PMS offloads by a ramp; the battery books its charge-efficiency loss; every generic scenario
closes its energy balance on the terminal and the SoC basis and gives the same results under
any order of its units list (canonical unit order); `mcpowersimpy verify` forms the D4.2 Ch. 8
verdicts per item with fit evidence (item 4) and a time-step study (item 5), and a CI recipe
regenerates the KPI reports of the curated examples (D4.2 Conclusion); the KPI book separates
blackouts of dead islands from saturated islands. Acceptance: every example and template
verified (`docs/verification/wp8_verification.md`), closure and permutation tests over all
generic scenarios, all curated examples within the dt-study bounds
(`docs/verification/dt_study.md`), compare, sweep and the C3 strategy in the fast tier, local case
pack verified. Every KPI change is reported by cause in its commit. Deviation No. 27 added
(`docs/d42_deviations.md`); case-pack repository design note `docs/case_packs.md`.

WP7 (scenario packs) is complete: the scenarios are split into annotated templates, curated
examples and test fixtures with one discovery rule; the generic examples (SST vessel C1 to C3,
conventional AC baseline, SST GFM/GFL sequences) run on the v1 models with public data, with one
deliberate re-capture (`sst_vessel_v1.json`) attributed step by step in
`docs/verification/wp7_v0_1_to_v1.md` (AFE efficiency: proxy from Ghimire 2022 diode-rectifier
data); new model hooks (generator loss and its run record, efficiency `rating_w` and
`quadratic_loss_pu`, the `BatteryPack` ECM law, load references); a two-sided scale-up exemplar
(base, split, degraded with a BESS ride-through) with every rating sourced or a stated sizing
rule. Acceptance: every example and template passes `verify_run` (D4.2 Ch. 8 list plus terminal
energy closure within 1e-8, largest 1.02e-9; `docs/verification/wp7_examples.md`); the fixtures
and the R/V Gunnerus example keep every KPI at relative tolerance 0. Strategic loading in C3
selects no cycle on the v1 SFOC curve and chain losses (diagnosis in the difference page; no
strategy change in WP7). Project case packs stay outside the repository and are verified by the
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
report rebuilt on the KPI book. Acceptance: the paired-run KPI table of C2 vs C3 regenerated from
the command line equals the in-memory gains bit for bit (`docs/verification/wp5_paired_runs.md`);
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
event (equal to the two-event result); the `sst_vessel` snapshot and the v0.1 golden values are
unchanged. Deviations Nos. 15 to 18 added (`docs/d42_deviations.md`).

WP3 (fuel-cell branch per D4.2 Sec. 4.3.2 and 4.4) is complete: current-reference command for
mode `I`, `FuelCell` rework (PR/CR modes, D4.2 states, BoP current, hydrogen flow, voltage-decay
and hours-at-load degradation, rating check), `FcLvdcConv` minimum draw and network checks,
`FuelCellSystem` (option B), public generic fuel-cell data and scenarios. Acceptance:
hand-calculation tests, H2 consistency within 1e-6, option A equal to option B with the same
converter model within 1e-9, minimum load in option A without a solver error, FC trip with the
BESS on LVDC balanced with no power into the stack; the `sst_vessel` snapshot and the v0.1
golden values are unchanged (`eta_net` now a fraction). Deviations Nos. 12 to 14 added
(`docs/d42_deviations.md`).

WP2 (component models per D4.2 Ch. 4 and generic data with provenance) is complete: converter
loss models and fits, AFE, DAB, inverter, DC hub and FC converter extensions, battery envelope,
thermal state and SoH law, transformer tap, genset L1 load sharing, drive efficiency, stochastic
hotel load, public generic datasets and the loss-fit report. Acceptance: hand-calculation tests
per unit, efficiency within +-0.3 % absolute at every supplied point with the model of record
(`docs/verification/wp2_fit_report.md`), no NaN/Inf, limit flags; the `sst_vessel` snapshot and
the v0.1 golden values are unchanged. Deviations Nos. 2 to 4 adopted, Nos. 7 to 11 added
(`docs/d42_deviations.md`).

### Added
- Case packs (WP9; `docs/case_packs.md`): `examples/case_pack_template/` (was
  `examples/plugin_example/`) is a runnable case-pack template with its own data root
  (`@casepack_example/`), a scenario that extends `@mcpowersimpy/examples/sst_vessel/sst_vessel.yaml`,
  a test that runs `mcpowersimpy verify --strict` on every scenario of the pack, a CI template and
  the guide "How to build your own case pack"; pin form `mcpowersimpy >=1.0,<1.1`. New package
  commands `mcpowersimpy reports [ROOT ...]` (run, verify, report and paired compares of any
  scenario root; `tools/ci_reports.py` is now a wrapper) and `mcpowersimpy snapshot capture|compare`
  (KPI snapshots of any root; `tools/kpi_snapshot.py` keeps the repository labels and regression
  KPIs on the same functions); scenario discovery `mcpowersimpy.config.discovery`;
  `tools/dt_study.py --root/--json/--md` for a case pack's scenarios. CI job `wheel`: builds the
  wheel and the sdist, checks their contents, installs the wheel in a fresh environment and, outside
  the checkout, verifies every packaged example and template and runs the template's test.
- Package data (WP9): the curated examples and templates, the generic data and the dt-study
  record ship in the wheel under `mcpowersimpy/share/` (`src/mcpowersimpy/share/`: `examples/`,
  `templates/`, `data/generic/`, `verification/`); built-in data root `@mcpowersimpy/` next to
  `@generic/`; root-qualified `extends` (`extends: "@mcpowersimpy/examples/..."`, also for case
  packs); `run`, `sweep`, `trace` and `verify --scenario` accept `@<root>/<path>`; new command
  `mcpowersimpy examples [--copy DIR]`. Every packaged and fixture scenario names the generic data
  as `"@generic/..."`, so it runs from any folder. `mcpowersimpy verify` reads the packaged fit
  evidence and dt-study record from an installed package. The editable install and a built wheel
  resolve the same files (same KPIs and data-file hashes); the sdist and wheel contain only the
  package. KPIs unchanged; dt study regenerated for the new scenario fingerprints (all PASS).
- EEMS API released as version 1.0 (WP9; `docs/modules/eems_api.md`). The development steps 1.1
  (WP8: units addressed by name, `UnitObs.rating_w` and `output_port`) and 1.2 (WP9) were
  internal and are not published; from 1.0 on the API version changes only with the strategy
  contract (additions minor, breaking changes major), independent of the simulator version. New
  present-state estimates `io.soc(role)` (state at the start of the EEMS run, defined at k = 0)
  and `io.transfer(role, port, p_w)` (loss model of a unit); `SocChargePlan` is ported to them
  and `io.observe()` (bit-identical KPIs of `subsystems/bess_charge`).
- `tools/kpi_snapshot.py compare --map OLD=NEW` (WP9): explicit pairing of a renamed scenario.
- Strategic loading (C3 strategy) options (WP8; `docs/modules/supervisors.md`): memo of the
  fuel-rate function per operating point (results unchanged, every KPI at relative tolerance 0),
  `fuel_basis: legacy | plant` (default `legacy`; `plant` = the genset's own `fuel_rate_at`) and
  `bound_candidates_to_sfoc_range` (default false: unbounded). A fast-tier test runs a full
  strategic-loading cycle on a convex SFOC curve with each combination (strategy coverage in that
  test 76 %).
- Closure report terms (WP8, `verification/checks.py`): `bus_residual_kwh` and
  `closure_net_of_residual_rel`. The terminal closure of a run equals minus the integrated
  solver bus residual (`templates/system`: -1.02e-9, net 5e-17); all generic scenarios close to
  1e-12 net of it (test).
- Bus channel `bus.<b>.dead` (WP8; KPI profile): 1 while the bus belongs to an island with running
  units but no balancing unit (the dead island the engine accepts under the bus-loss interlock).
- Deviation No. 27 (relative case vessel pack not in D4.4; generic SST vessel as the vessel-level
  case; RV NorthStar with T7.2 / D4.5) and `docs/case_packs.md` (design note for project case
  packs in a separate repository, WP9).
- `mcpowersimpy verify RUN_DIR` (WP8; `docs/modules/verification.md`, D4.2 Ch. 8 "verified"
  list): one verdict per item (1 sequences, 2 conservation, 3 limits, 4 loss maps, 5 numerics,
  6 KPI targets; PASS, FAIL, PASS (flagged), N/A with reasons), `verify.json` and `verify.md`
  in the run folder and a verification section in `kpi_report.md`. The scenario is reloaded from
  the recorded chain (LF SHA-256 checked). Item 4 classifies every loss-model source against the
  new fit evidence `data/generic/efficiency/fit_evidence.json` (`tools/fit_loss.py`): published
  curves within +-0.3 % PASS (flag `scaled` for per-unit curves), proxies (diode-rectifier curve
  as AFE efficiency, Ghimire drive chain outside its class) and synthetic data N/A; item 5 reads
  the dt-study record by scenario fingerprint; item 6 with a rule-based EEMS is N/A (targets
  assessed with optimised strategies in T4.4). Declared outcomes in a new optional scenario
  block `verification` (`scale_up_degraded` declares its 3.4043692 kWh unserved). The checks of
  `tests/system/verification.py` moved into `mcpowersimpy.verification` (tests re-export them).
- Time-step study `tools/dt_study.py` (WP8; `docs/verification/dt_study.md`, `dt_study.json`):
  every curated example at dt = 0.25, 0.5, 1 and 2 s over a common horizon, supervisor and PMS
  periods held in seconds; all 13 within the bounds (fuel, H2 and specific fuel 0.5 %, losses
  1 %, SoC 0.005, closures 1e-8); largest specific-fuel deviation 0.046 % (scale-up, stochastic
  hotel load), SST vessel cases below 2e-4 %.
- CI recipe `.github/workflows/kpi-reports.yml` with `tools/ci_reports.py` (WP8; D4.2
  Conclusion): run, verify and report of every curated example and template, paired
  comparisons, verdict summary and artifact; dt study on manual dispatch. Local result: all 17
  verified (`docs/verification/wp8_verification.md`).
- In-process command-line tests (WP8; `tests/system/test_cli_inprocess.py`): C2 and C3 windows
  through `run`, `verify`, `report` and `compare` (gains equal to the books), `sweep`, so that the
  C3 strategy and `compare` run in the fast tier on every OS and Python version.
- Generic rule-based EEMS `GensetPeakShaving` (WP8; `docs/modules/genset_peak_shaving.md`): genset
  peak shaving and low-load recharge by BESS converters, configured by unit lists (groups of
  watched gensets and the converters they may command) instead of role names, so the same
  strategy runs on one chain or on several sides (D4.2 Ch. 7). Feedback on the measured genset
  output on the online rating, SoC window, storage and converter windows, optional load ramp,
  hold-off while listed units are not in RUN (a PMS ride-through acts alone), no charge while a
  watched genset starts or stops; references only, the PMS keeps genset start/stop, breakers and
  ties. New examples `sst_vessel_c2_generic_eems.yaml` (C2 plant, cross-check with the legacy
  rule), `scale_up_eems.yaml` and `scale_up_split_eems.yaml`; results and reasons in
  `docs/verification/wp8_generic_eems.md`. KPIs of all earlier scenarios unchanged (relative
  tolerance 0).
- Energy closure over all generic scenarios (WP8; `tests/system/test_energy_closure.py`):
  terminal closure and SoC-basis closure (prime, served, stored energy from the SoC, converter
  and storage losses, RC capacitor energy, curtailed energy) for every template, example and fixture (fast tier:
  900-step windows of the long runs; slow tier: full runs). After the series term of the
  start-of-step OCV booking (computed from the logged SoC) the SoC-basis rest is at most
  1.02e-9 relative; the series term is split into explicit computed terms: the quadrature of
  the start-of-step OCV, within its analytical bound (1/2) Q h b_max sum ds^2 (largest 3.5e-5 of
  the throughput at dt 1 s; 8.2e-4 in the dt = 60 s SoH fixture), the capacity fade (stored
  energy changing with the SoH at constant SoC; -0.673 kWh in the SoH fixture) and the
  difference to the book's mean-SoH basis (-0.681 kWh there). `verify_run` reports the terms.
- EEMS API 1.1 (WP8; additive, plugins written for 1.0 run unchanged): a unit name that is not a
  declared role addresses the unit; `UnitObs.rating_w` (rated active power, the genset PMS
  rating for gensets) and `UnitObs.output_port`.
- Two-sided scale-up exemplar (WP7; `scenarios/examples/scale_up/`, D4.2 Sec. 2.2): four 3.5 MVA
  gensets (3.2 MW engines by the sizing rule), two 6 MW AFEs, four 2.0 MW propulsion drives on a
  3 h multi-mode shaft trace (`data/generic/load_profiles/scale_up_multimode.csv`, generated by
  `scale_up.mission.yaml`), thrusters, DABs to an 1100 V LVDC, 1.5 MWh BESS, 400 kW fuel cells and
  LV inverters per side; base, split and degraded (AFE B trip, MVDC tie closed by a PMS rule after
  30 s) configurations. Every rating sourced or a stated sizing rule (`data/generic/SOURCES.md`).
  Degraded: BESS ride-through by PMS rules (LVDC tie opened, DAB B regulates MVDC B from the
  side-B BESS until the MVDC tie closes); zero unserved energy for a trip in manoeuvring (DAB,
  BESS energy and SoC dip equal to the hand values), 3.404 kWh unserved for the trip in slow
  steaming where the 1.5 MW battery power limit binds (reported, not resized). Equal DAB
  priorities on the tied LVDC are rejected by the network check (priorities A 1, B 2).
- `verify_run` terminal energy closure books the unserved and curtailed energy of the balance
  (island slack) and reports them separately; unserved and curtailed energy must still be zero
  unless the scenario declares them (WP7 commit d; values of the earlier examples unchanged,
  their slack is zero).
- Curated examples and templates (WP7; `scenarios/README.md`): SST GFM and GFL sequence
  examples (`scenarios/examples/sst_sequences/`, v1 copies of the sequence fixtures), templates
  `unit`, `subsystem`, `system` and `mission` (shaft power trace through a drive chain, PMS
  sequence, EEMS strategy by its registered name), the annotated mission-generator spec, and a
  README per example folder.
- Example verification (WP7; `docs/verification/wp7_examples.md`): `tests/system/verification.py`
  (`verify_run`) checks every example and template against the D4.2 Ch. 8 list (residual, limits,
  sequences, numerics, stage efficiency at non-zero through power with standby loss reported
  separately) and terminal energy closure (target 1e-9, tolerance 1e-8; largest 1.02e-9).
- Genset generator loss model (WP7; `docs/modules/ac_generator_set.md`): `generator_loss`
  (`quadratic_loss_pu` on the generator rating, default `s_rating_va`), P_gen = a0 S_g + a1 |D| +
  a2 D^2 / S_g drawn in RUN in an active mode, exclusive with `rs_pu` and `p_fixed_loss_w`;
  channel `P_gen_loss_W` only with the model. The run record holds per genset `loss_model`
  (`generator_loss`, `stator_fixed`, `none`), `fuel_power_basis` and the ratings, and the report
  lists them ("Genset models"), so a lossless generator is visible.
- Efficiency curve rating (WP7; `docs/modules/loss_models.md`): optional `rating_w` on `pwl_1d`
  and `pwl_csv_1d` (per-unit base independent of the axis bus; end hold kept on the rescaled
  axis, so a Ghimire curve holds its 5 % value below 5 % of the rating) and the loss model
  `quadratic_loss_pu` (a0, a2 in pu of `rating_w`, default the axis bus S_base). Without
  `rating_w` results are unchanged.
- `BatteryPack.ecm` (WP7; `docs/modules/battery_pack.md`, `plant/storage/ecm.py`): `constant`
  (default, the constant r0, r_p, tau_p) or `linear_cell`, a cell law X = b0 + b1 SOH + b2 T +
  b3 SOC for R0, R1, C1 (Tran et al. 2021 form; CSV or inline coefficients, clamp ranges) scaled
  from cell to pack with `n_series`, `n_parallel`, evaluated once per step at the start-of-step
  state; channels `r0_ohm`, `rp_ohm`, `tau_p_s`, `ecm_clamped` only with a law.
- Chen et al. (2023) DAB curves per direction (WP7): `tools/gen_chen2023.py` writes
  `data/generic/converters/dab_chen2023_{forward,reverse}_pu.csv` for `directional` efficiencies.
- Offline load traces (WP6; D4.2 Sec. 4.7, 6.5; `docs/modules/load_traces.md`):
  `TimeSeriesLoad` imports CSV or Parquet traces of electrical power, shaft power
  (`quantity: shaft_power`) or shaft torque and speed (`torque_speed`, rad/s or r/min;
  regeneration clipped to 0 and reported), with ISO-8601 or Parquet timestamp times
  (`time_format`, `t_start`), `time_origin`, the alias `hold` for `previous`, exact step means
  over [t_k, t_k + dt] (`resample: step_mean`, keeps the trace energy), a coverage check of the
  run horizon (`coverage`) and the optional sidecar `<stem>.meta.json` (trace format version 1,
  provenance). Channels `P_shaft_demand_W` and `P_shaft_unserved_W` for shaft traces.
  `mcpowersimpy.io.traces` (`read_trace`, `Interpolant`).
- Drive chain of a load (`drive_chain`, WP6; `plant/drive_chain.py`): stages from the bus to the
  shaft (for example inverter and motor, D4.2 Fig. 9), each on the `input` or `output` power
  basis with its own rating; both directions as exact closed forms (no iteration); strict
  monotonicity checked at build. A fully served shaft demand gives the shaft power exactly.
  `ConstantPowerLoad` and `TimeSeriesLoad` accept it in place of `drive_efficiency`.
- `runtime.duration_s` (WP6): the horizon T = steps dt; `steps` is derived (a whole number of
  steps); both may be given when consistent.
- KPI book `energy.loads.<u>.{terminal_kwh, shaft_kwh, drive_loss_kwh, shaft_demand_kwh}` for
  loads with a drive (WP6).
- `Unit.bind_run(dt_s, steps, buses)`: called once by the engine before the first step.
- Segmented mission generator (WP6; `mcpowersimpy.loads.mission`,
  `docs/modules/mission_generator.md`): shaft power P = f P_e,max (U/U_s)^3 (Najjaran and
  Skjetne 2025; f vessel-specific, default 0.83) over constant-speed and linear-ramp segments
  given by duration or distance; exact zero-order-hold sample means that keep the segment
  energies (2025, eq. 2), optional segment means, propulsor shares. Command
  `mcpowersimpy trace mission SPEC --out FILE`; example spec
  `scenarios/generic/missions/najjaran_transit_example.yaml`.
- Offline mcsimpy bridge (WP6; `mcpowersimpy.loads.mcsimpy_bridge`,
  `docs/modules/mcsimpy_bridge.md`): R/V Gunnerus 3-DOF manoeuvring model of mcsimpy (optional,
  `pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3`) with a speed PI (conditional
  integration) and a heading PD; shaft power P = X max(u_r, 0) / eta_D, zero-order-hold output
  means, provenance (mcsimpy commit, parameter file hash, full spec) in the sidecar. Command
  `mcpowersimpy trace mcsimpy SPEC --out FILE`. Committed trace
  `data/generic/load_profiles/mcsimpy_gunnerus_transit.csv` (2100 s, 139.0 kWh) and scenario
  `scenarios/generic/systems/mcsimpy_gunnerus_transit.yaml` (two propulsors through the Ghimire
  et al. 2022 inverter and motor).
- Trace writer `mcpowersimpy.loads.trace_format.write_trace` (WP6): CSV (shortest round-trip
  floats) or Parquet, with the sidecar (data SHA-256, column semantics, span, zero-order-hold
  energies, generator input).
- Command line `mcpowersimpy run | report | compare | sweep` (WP5; `docs/modules/cli.md`):
  `compare` forms the D4.2 Ch. 8 paired-run gains (energy, also SoC-corrected, fuel, H2, CO2,
  BESS and FC life with weights) from two run folders with fairness checks (time base, load
  demand, load data files, end SoC; `--strict`) and writes `compare.{json,md,csv}`; `sweep` runs
  grid or zip parameter sweeps over dotted scenario paths (named list items) in a process pool and
  writes `sweep.{json,csv}`; `report` regenerates the report of any v1 run folder, recomputing the
  KPI book from the logged channels when the folder has none. `mcpowersimpy-run` and
  `mcpowersimpy-report` remain as aliases; `python -m mcpowersimpy SCENARIO` runs as before.
- `docs/verification/wp5_paired_runs.md` (C2 vs C3 through the command line).
- KPI book: `energy.storage_delta_ocv_kwh`, `fuel_cells.<u>.k_eol_used`; battery ratings
  `soc_init`, `soh_init` and `ocv_points`.
- KPI book (WP5; D4.2 Ch. 8; `docs/modules/kpi_book.md`): `kpis.book` in every run summary,
  from every committed row: energy per source, prime energy (also SoC-corrected), stored-energy
  change, served and demanded load energy; fuel per genset and per fuel, mean SFOC, fuel energy,
  hydrogen mass; CO2 (also per kWh served and from shore supply) and NOx; per-stage losses, shares
  and efficiencies (genset on the air-gap power, package review S4); unserved energy and
  duration, blackout events, per-load unserved, clipped and curtailed energy; bus residuals and
  DC-bus voltage deviation; time per limit flag, ramp violations as events, spinning reserve;
  battery throughput (Ah and kWh), EFC on the Ah basis, mean and maximum |C-rate|, SoC statistics,
  SoC deviation (Reddy et al. 2024), SoH change, E_nom; fuel-cell degradation inputs (V_decay,
  Phi_J, k_eol); genset starts, stops, running hours and mean load; time per PMS state and
  rejected commands by source; aging indices with weights and costs with prices (scenario block
  `kpi`). `kpi.book.from_run` recomputes the book from a run folder (exact for the `full`
  profile at decimation 1).
- Fuel data `data/generic/fuels/fuels.csv` (IMO MEPC.364(79) LCV and C_F; hydrogen) and genset
  parameters `fuel`, `lhv_mj_per_kg`, `emission_basis` and `nox` (specific NOx curve, channels
  `nox_flow_kg_s`, `nox_kg`); the CO2 factor defaults to the fuel's C_F, an explicit different
  factor overrides it with a build warning; factor, origin and basis in the run record.
  `kpi.emissions.imo_nox_limit_g_per_kwh` (MARPOL Annex VI reg. 13 Tier limits).
  `PowerSource.co2_g_per_kwh` (shore or grid supply).
- Convex fuel models for EEMS strategies (`docs/modules/sfoc_convex.md`):
  `ACGeneratorSet.fuel_rate_at`, `plant.producers.sfoc.fuel_rate_model` (`hull`: lower convex
  envelope with LP segments; `quadratic`: least squares with c >= 0), `EemsIO.fuel_model`; the
  measured SFOC curves are unchanged (the Sørensen variable-speed curve keeps its two minima).
- `BatteryPack.v_nom_v` (datasheet nominal voltage for E_nom; default OCV(SoC = 0.5)); E_nom and
  its basis in the unit ratings.
- Channels `unit.<u>.lc_state` (lifecycle state code, kpi profile) and `system.reserve_w`.
- EEMS API 1.0 (WP5; D4.2 Sec. 6.4 and Ch. 7; `docs/modules/eems_api.md`): strategy classes
  (`control.eems.EemsStrategy` with `set_objectives`, `plan(t, h)`, `step`; `PlanFollower`
  applies a plan sample-and-hold) and the simulator side `EemsIO`: typed `observe()` (bus
  V/I/P, unit states, SoC, SoH, temperature, k_eol, flags, roles and role locks, capability and
  margins, PMS state, recent KPIs, command results), `forecast(h)` (`perfect` from the load
  profiles and the timeline load events, `persistence`, `none`; seeded relative error),
  references p*, v* (new: balancing setpoint held until the next run), i*, limits and taps, each
  with a `CommandResult` (accepted, or rejected with a code and reason; `achieved` value after
  the step), and PMS requests (`io.pms.sequence`, `io.pms.unit`) executed at the next PMS tick
  through the state machine, the genset groups and the plant operations with permissives and the
  role lock. Rate contract checked at load (EEMS period a multiple of the PMS period; plan rate a
  multiple of the EEMS period). Scenario blocks `supervisor.objectives`, `plan`, `forecast`,
  `observation`; timeline event `objectives`; run KPIs `kpis.eems`.
- Measurement layer (WP5; D4.2 Sec. 3.2 and 3.3): pure delay or first-order lag (exact
  discretisation) and seeded zero-mean Gaussian noise on observed signals (`sigma` or `sigma_pu`)
  per channel pattern; applied to the EEMS observation and to the baselines' SoC and bus-demand
  inputs; measured values logged as `meas.<signal>`. Off by default (bit-identical runs).
- Plugins through entry points (WP5; package review S2; `core.plugins`): strategies
  (`mcpowersimpy.strategies`, a strategy class or a supervisor function), unit types
  (`mcpowersimpy.units`) and data roots (`mcpowersimpy.data_roots`, data paths `@<root>/...`;
  built-in `@generic`). Name clashes, load errors and API major versions are reported at load
  with the entry point and its distribution; `supervisor.config` is validated by the strategy's
  `config_model`. Example package `examples/plugin_example/`.
- Genset PMS method `eems` (WP5): the EEMS requests genset starts and stops; the group runs the
  start and stop procedures with `n_min` and dwell times.
- `Unit.forecast_p_w(t)` for `ConstantPowerLoad`, `TimeSeriesLoad` and `StochasticHotelLoad`
  (deterministic part).
- `tools/kpi_snapshot.py` (WP5): full-precision KPI snapshot of every generic scenario
  (`capture`, process pool, flattened `summary.kpis` plus the regression KPIs of C1 to C3, git
  commit and scenario hashes; `--include-local` only under `outputs/`) and comparison of two
  snapshots (`compare`, relative tolerance 1e-12 by default; changed, new and removed keys and
  scenarios). Used before every commit proposal.
- Run record (WP5; package review S3 and WP4 W1): `buses` with the bases of every bus
  (`v_base_v`, `s_base_va`, `f_base_hz`), `pms_events` (state-machine transitions, copied from
  the run summary) and unit `ratings` in SI (`Unit.ratings(buses)`; plant units by their
  `rating_port`, battery Q_nom, I_1C, V_nom = OCV(0.5) and E_nom, genset and fuel-cell ratings);
  summary key `bus_info`. Parquet time series carry the schema metadata key `mcpowersimpy`
  (record version, dt, decimation, bus bases, units; `io.writers.read_timeseries_metadata`).
- Genset PMS (WP4; `docs/modules/genset_pms.md`): load-dependent start/stop of genset groups
  (`pms.gensets`) with the start/stop table of Thorat and Skjetne (2017; High, High-High and Low
  limits with delay timers per number of online gensets, standby order) or the online set of
  Thorat, Skjetne and Osen (2021; least online capacity with gamma loading and optional N-1
  redundancy, exact enumeration), both with delays and dwell times; genset start as engine
  start, synchronisation timer `sync_s` and breaker close, stop with offload `offload_s`
  (PowerSysSim Sec. 2.2.6). `ACGeneratorSet.rated_power_w()`. Generic scenarios
  `systems/conventional_ac_genset_pms.yaml` and `systems/conventional_ac_genset_pms_online_set.yaml`.
- PMS state machine with start/stop sequences as scenario data (WP4; D4.2 Sec. 5.2 and 5.2.1,
  deviations Nos. 16 to 18; `docs/modules/pms_fsm.md`): states IDLE, STARTING, RUN, STOPPING,
  FAULT; steps with actions, wait conditions (guards, `dwell_s`) and timeouts; `run_when_ready`,
  `handover`, reference ramps; TIMEOUT to the safe state (stop sequence, then FAULT, or emergency
  stop); fault rules `degrade` (with escalation), `stop`, `trip`; role lock against timeline and
  supervisor commands; static check of every sequence on the topology at build; initial
  `black_bus` or `live_bus`; timeline event `pms` (`start`, `stop`, `reset`); channels `pms.*`,
  summary `pms_events`. Consumers are not stopped by the bus-loss interlock or the emergency
  stop unless `include_consumers: true` (on `pms.bus_loss` and a sequence's `emergency_stop`): a
  load that loses its supply keeps its demand, booked as unserved power on the dead island, which
  the engine accepts when its bus was energised earlier in the run. Generic scenarios `systems/sst_gfm_start_stop.yaml` (D4.2 Table 2),
  `systems/sst_gfl_start_stop.yaml` (Table 3), `systems/sst_gfm_timeout.yaml`,
  `subsystems/fc_chain_start.yaml`.
- Topology: several balancing units on one AC island must form a droop (or isochronous) set;
  a priority order is reported as a problem (two voltage sources forming one AC bus; WP4,
  PowerSysSim Sec. 2.3.3). No existing scenario is affected.
- PMS plant operations and interlocks (WP4, `docs/modules/pms_fsm.md`): every timeline (and PMS)
  command passes `control.pms.plant_ops` with start permissives (guards `state`, `tie`, `bus`,
  `signal`), a tie close check (setpoint synchronism `sync_dv_pu`, `sync_df_pu` when both sides
  are energised; rejection when the merged island has no valid balancing set), rule interlocks
  with a delay (trip cascades, protection such as reverse power) and the bus-loss interlock (the
  running units of an energised island that lost its last balancing unit are stopped; `trip` or
  `off` selectable). Scenario block `pms` (`permissives`, `interlocks`, `bus_loss`); run KPIs
  `kpis.pms`. A fuel-cell trip now stops its converter with one event.
- AFE grid-forming (WP4; D4.2 Sec. 4.2.1, deviation No. 15): `AFEMvacMvdcConverter` modes `Vf`
  and `droop` regulate its AC port (DC-side limits mapped to the AC port). Regulated-port choice
  per instance (`Unit.balancing_ports`, unit field `regulated_port`, `port` of a `mode` event):
  `DABMvdcLvdcConverter` with `regulated_port: mv` holds the MVDC bus. `Unit.mode_ports`,
  `Unit.output_port()`; the port choice is part of the topology key.
- Derated operation (WP4; Reddy et al. 2023): timeline and PMS action `derate {unit, factor}`,
  `Unit.set_derate`.
- Supervisor tap command (WP4, moved from WP2): `SupervisorView.set_tap`, `Commands.tap`; the
  configured tap is restored before the next supervisor run.
- Network solver: transfer clip (WP4). A follower (`P`, `I`) with ports on two or more islands
  whose reference draws from an island that cannot deliver, or feeds an island that cannot
  absorb, is reduced after routing and before priority shedding; the balancing set of its other
  island takes over. The reduction is booked as clipped power: `Solution.clipped_unit_w`,
  channels `unit.<u>.P_clipped_W` (units with two or more ports and a mode `P` or `I`) and
  `system.clipped_power_w`, KPIs `total_clipped_energy_kwh` and `max_clipped_power_w`.
  Generic scenario `subsystems/circulation_loop.yaml` (back-to-back loop; DAB clipped at the AFE
  limit) and `tests/integration/test_solver_clip.py`.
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
  v0.1 classes (v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).
- v1 engine (`core/engine.py`, `core/timebase.py`, `docs/modules/engine.md`): fixed-step
  timebase with multi-rate supervisor and time-ordered timeline events (mode, reference,
  lifecycle, tie), commands held until the next supervisor run, topology check per step, L1
  balance, commit; run KPIs (unserved and curtailed energy, residuals, solver convergence, unit
  flow problems). The v1 engine replaces the v0.1 engine (see Removed). Opt-in
  `runtime.initialization: steady_state`: step 0 is solved without
  ramp limits, so units start at the operating point of the first step (default `none`
  unchanged).
- Columnar logging of v1 runs (`io/timeseries.py`, `docs/modules/logging.md`): channels
  declared before the run, preallocated float64 buffers, log profiles `kpi`, `standard`
  (default), `full` with extra channel patterns and decimation; KPI channels per unit type
  (`Unit.kpi_channels`); a unit must return exactly its declared channels.
- Writers (`io/writers.py`): `timeseries.parquet` (default) or `timeseries.csv` (full precision)
  and the run record `run.json` (`io/run_record.py`): software versions, git commit, scenario
  files with LF-normalised SHA-256 (overlay chain included), runtime and solver settings,
  logging, units, data-file provenance, KPIs and event logs. Command line option
  `--format parquet|csv`. A 6 h mission at 1 s uses about 200 MB (v0.1: about 1.2 GB).
- Supervisor interface (`control/interface.py`, `docs/modules/supervisors.md`): read-only view
  with unit and bus roles, commands `limit_output`, `follow_output`, `follow`; commanded port
  limits in the unit contract (`Unit.set_limit`, `limited_capability`). Supervisor type
  `SocChargePlan` and the charge command (`control/charging.py`).
- Routing in the network balance: a deficit (surplus) of an island first reduces the balancing
  units of other islands that draw from (feed into) it, so that their islands' other balancing
  units take over, before loads are shed.
- Tests: engine, charging and logging integration tests. Before the v0.1 engine was removed, the
  two engines were compared on every generic scenario: C1 to C3 within 1.1e-5 relative of the
  v0.1 reference KPIs, the other scenarios within 4e-5; the regression references remain the
  guard (they record the SHA-256 of the v0.1 and of the v1 scenario files).
- Converter loss models (WP2, `docs/modules/loss_models.md`): D4.2 quadratic loss fits as loss
  models applied in both directions with the standby loss a0 drawn at zero transfer;
  `quadratic_loss_current` (loss vs current, D4.2 DC hub at the battery-side current);
  `directional` (separate forward and reverse curves, for example AFE Q1/Q3); `table_2d`
  (efficiency vs power and the voltage of a named port, D4.2 inverter f_inv(p, V_dc));
  `fit_quadratic_loss` with non-negative coefficients and the efficiency error against the
  +-0.3 % target; exact first-order lag and time-limited overload helpers.
- AFE: inverter flow (Q3, `p_min_pu < 0`) with its current limit, selectable efficiency axis
  (D4.2 loss referred to the AC side), time-limited overload, optional DC voltage window
  interlock, P-loop lag. DAB: selectable axis, ISOP module current limits (`n_modules`),
  phase-shift lag, optional voltage window interlock. Inverter: rectifier flow, selectable axis
  (2-D map vs DC voltage), overload, optional interlock, P-loop lag. `DcDcConverter`: mode `I`
  (CC), control port for references and current limits (battery side of a DC hub), current
  limit, slew, current-loop lag, optional voltage window interlock. `FcLvdcConv`: LV and stack
  current limits, power ramp, stack and LV voltage window interlock (modes and combined map in
  WP3). All new parameters default to the previous behaviour.
- `BatteryPack` (WP2): PWL C-rate envelope over SoC (`c_rate_envelope`, HES background note);
  lumped thermal state with exact discretisation and optional current derating (`thermal`);
  capacity-fade law of Wang et al. (2011) at cell level in equivalent-throughput form
  (`soh_model`, LiFePO4 constants, A(r) table required); terminal-voltage window
  (`v_term_min_v`, `v_term_max_v`, the battery-side CV taper); per-unit mirrors of the OCV and
  terminal voltage; flags `flag_soc_limit`, `flag_v_window_limit`, `flag_temp_limit`.
- `AcTransformer` (WP2): tap position with limits and the timeline event `tap`; copper loss at
  the actual secondary current; core loss at a selectable port; optional reactive accounting
  (leakage reactance and magnetising susceptance, `include_reactive`); secondary-voltage
  estimate with window flag.
- `ACGeneratorSet` load sharing at L1 (WP2): the droop law is derived from the governor
  parameters (`governor: droop` or `isochronous`, `speed_droop_percent`, `f_no_load_hz`, rating)
  unless the scenario gives one; isochronous gensets share equally in per unit at f_ref; mixed
  droop and isochronous sets (`core.solver.share_mixed`); static bus frequency channel `f_hz`.
- Drive efficiency for `ConstantPowerLoad` and `TimeSeriesLoad` (D4.2 propulsion load: P_useful
  = eta_drv P, the unit loss is the drive loss) and the per-load channel `P_unserved_W`.
- Loss-fit report (WP2, `reporting/fit_report.py`, `tools/fit_loss.py`,
  `docs/verification/wp2_fit_report.md`): quadratic loss fits of the efficiency data against
  the +-0.3 % target with the model of record (quadratic or table); acceptance tests on the
  generic data and, locally, on the case-pack vendor curves (`tests/system/test_case_pack_fits.py`,
  skipped without project data).
- Generic data (WP2): `battery/wang2011_lfp_life_model.csv` (Wang et al. 2011, Table 3,
  LiFePO4) read through `soh_model.a_points_file`; provenance of every new value and of the
  sources checked and not used in `data/generic/SOURCES.md`.
- Generic scenarios (WP2): `units/afe_q3_overload`, `units/battery_envelope_thermal_soh`,
  `units/genset_droop_sharing`, `units/hotel_stochastic`, `units/propulsion_drive` (drive
  efficiency 0.927 from Regulation (EU) 2019/1781), `subsystems/dab_regulates_lvdc` (DAB holds
  LVDC with the hub converter in standby), with behaviour checks in
  `tests/system/test_wp2_scenarios.py`.
- Public genset SFOC data (WP2, `data/generic/genset/`, provenance in `SOURCES.md`): NTNU HML
  400 kW engine at fixed and variable speed (digitised from Sørensen et al. 2017, Fig. 7(b)),
  Perkins 4008TAG1A data sheet table, Zahedi et al. 2014 Tables A.1 and A.2; genset
  `fuel_power_basis` values `electrical` (alias of `p_out`) and `mechanical` (shaft power) with
  `engine_rated_power_w`, the per-unit base of the SFOC lookup on the mechanical basis, required
  by validation for SFOC curves on load in pu (`p_internal` keeps its v0.1 base, the generator
  rating). No scenario sets `fuel_power_basis`; no snapshot scenario uses the new data (planned
  for WP7).
- Public component datasets (WP2, provenance in `data/generic/SOURCES.md`): Ghimire et al. 2022
  Table VIII component efficiency models (generator, motor, buck and boost DC/DC, inverter,
  diode rectifier) with sampled tables (5 % convention), quadratic loss fits and the battery
  efficiency models as a validation reference (`reporting/ghimire2022.py`,
  `tools/gen_ghimire2022.py`); MV DAB efficiency digitised from Chen et al. 2023, Fig. 18
  (measured and model-predicted points, both directions); LFP cell ECM coefficients of Tran et
  al. 2021 with a clamped reference function (`plant/storage/ecm_reference.py`). The fit report
  covers the new curves; no snapshot scenario uses them (planned for WP7).
- `StochasticHotelLoad` (D4.2 hotel model): phase base load, Ornstein-Uhlenbeck coloured noise
  with exact discretisation, scheduled block loads; seeded from the scenario seed and the unit
  name (`seed_rng`, called by the engine).
- Current-reference command for mode `I` (WP3): timeline event `current_reference`
  (`unit`, `i_a`; validated against the type's modes; the mode is not changed) and supervisor
  command `SupervisorView.set_current` (`Commands.follow_current`; mode `I` until the next
  supervisor run, then the configured mode, power reference and current reference return).
  `Unit.set_current_reference` and `current_setpoint`; the quantity and sign are those of the
  type's `i_set_a`, which stays the initial value. Used by `DcDcConverter` and `FcLvdcConv`
  in mode `I` (`tests/integration/test_current_reference.py`).
- CI step `ruff format --check .`; `.git-blame-ignore-revs` lists the formatting-only commit
  of WP3; `ruff` pinned to `>=0.14.10,<0.15` in the `dev` extra.
- `FuelCell` rework per D4.2 Sec. 4.4 (WP3), stack models in `plant/producers/fc_stack.py`
  (shared with the planned `FuelCellSystem`): polarization `table` (quadratic fit) or `linear`
  (Reddy et al. 2024); BoP `table`, `polynomial` or `lumped`; fuel basis `sfc` (SFC or
  efficiency table, BoL/EoL with k_eol, EoL fallback) or `faraday` (n_cells, fuel_utilisation
  required); degradation `hours_at_load` (v0.1), `voltage_decay` (per-cell rates for low power,
  high power, transients and start-stop, constant or linear form; no default rates) or `none`.
  Hydrogen mass flow and mass (`mdot_h2_kg_s`, `m_h2_kg`), BoP current split (`I_net_A`,
  `I_bop_A`, deviation No. 13), D4.2 states as lifecycle labels with `fc_state` 0 to 5 and
  `n_starts` (deviation No. 12), lifetime KPI inputs `q_through_ah`, `phi_j`, `dv_v`.
  Modes `P` (PR) and new `I` (CR, current reference command), `Vdc` publishes the stack voltage
  v_fc(i_prev) on its bus. Minimum load (`p_min_pu` or `i_min_a`), power ramp
  (`ramp_p_pu_per_s`), optional PR/CR reference filter `tau_ref_s` (default off), usable-current
  cap at a P_net maximum (F8) and rating check against the model maximum (`rating_check`).
- Unit hooks `attach(buses)`, `state_labels`/`state_label()` and `summary_kpis()`; the run
  summary lists unit KPIs under `kpis.units.<name>` and lifecycle-event labels for typed states.
- `FuelCellSystem` (option B of D4.2 Sec. 4.3.2): fuel cell and isolated converter as one unit
  on the LVDC port, system efficiency `converter` (loss model or output-power curve composed with
  the stack) or `combined_map` (BoL/EoL efficiency vs p_out per unit or stack current, lerp with
  k_eol, lumped BoP required); modes `P` (PR) and `I` (CR); ratings and limits refer to the LVDC
  output. The fuel `sfc` table and the degradation load regimes refer to `fuel.power_ref`:
  `stack` (stack net power on the stack rating at the rated output; default with a converter
  model) or `output` (LVDC output; default with a combined map, which includes the converter).
  With the same stack and converter model, option B gives the same stack current, power, loss,
  hydrogen flow (sfc and Faraday bases) and voltage decay as option A within 1e-9
  (`tests/integration/test_fc_chain.py`).
- `FcLvdcConv`: minimum stack draw `p_in_min_w` with `flag_p_min_limit` (a reference below the
  stack minimum delivers the minimum; the LVDC balancing set absorbs the surplus; the minimum
  takes precedence over the converter's power and current ramps, for example on the first step
  from zero); network build
  warnings for a minimum below that of a `FuelCell` in `Vdc` on dc_in and for a reverse window on
  a stack bus that cannot absorb (`p_min_pu: 0` recommended; `FuelCell.absorbs_power = False`).
  Option A chain roles: deviation No. 14.
- Unit hook `network_warnings(network)`, issued by `build_network`.
- Report: total hydrogen mass (`total_h2_kg`); fuel-cell output selected by unit type
  (`FuelCell`, `FuelCellSystem`), so an FC converter named `fc_*` is no longer counted twice.
- Generic fuel-cell data (WP3, public sources, `data/generic/SOURCES.md`):
  `fuel_cell/najjaran2025_fc_eta_vs_load.csv` (net efficiency vs load, Najjaran and Skjetne
  2025, Fig. 2; vertices from the vector paths of the same curve in OMAE2023 Fig. 1) and
  `fuel_cell/fc_voltage_decay_rates.csv` (Fletcher et al. 2016, Table 2, per cell). Generic
  100 kW stack: Reddy et al. 2024 linear polarization, P_min 10 %, ramp 0.1 pu/s; FC converter:
  Ghimire et al. 2022 boost loss fit.
- Generic fuel-cell scenarios: `units/fuel_cell_pr.yaml` (PR steps, ramp, voltage decay by
  regime, stop), `units/fuel_cell_system_cr.yaml` (option B, CR through the 10 s reference
  filter), `subsystems/fc_bess_lvdc_trip.yaml` (option A) and
  `subsystems/fc_system_bess_trip.yaml` (option B): FC and BESS on LVDC, load step and FC trip;
  checks in `tests/system/test_wp3_scenarios.py`.

### Changed
- Package cleanup (WP9): synthetic test curves and profiles used only by test fixtures and the
  fit report (`afe/eff_vs_power.csv`, the `eff_vs_power_generic.csv` curves of the BESS
  converter, DAB and LV inverter, `genset/sfoc_curve_generic.csv`,
  `genset/sfoc_curve_perkins_approx.csv`, `load_profiles/lvac_step_profile.csv`,
  `load_profiles/ship_mvdc_lvac_profile.csv`, `efficiency/pwl_example.csv`) moved from
  `data/generic/` to `tests/fixtures/data/` (not shipped; SOURCES section "Test data
  (synthetic)"); the fit report and the fit evidence cover the published curves only (verify
  item 4 of a fixture with a synthetic curve: N/A "no fit evidence" instead of N/A "synthetic").
  Pages renamed without WP numbers: `docs/verification/examples.md` (generated verdict table,
  was `wp8_verification.md`, now with the D4.2 check list) and `docs/verification/fit_report.md`
  (was `wp2_fit_report.md`); golden reference values `tests/unit/reference/plant_golden.json`
  (was `plant_golden_v0_1.json`); module pages and docstrings name the earlier plant
  implementation the reference model. KPIs unchanged.
- Examples (WP9): `sst_vessel_c1_no_bess.yaml` renamed `sst_vessel.yaml`;
  `sst_vessel_c2_generic_eems.yaml` replaced by `sst_vessel_eems.yaml`, an overlay of
  `sst_vessel.yaml`; KPIs unchanged. Regression reference `sst_vessel.json` (replaces
  `sst_vessel_v1.json`; `sst_vessel` values equal to C1). `templates/mission.yaml` uses
  `GensetPeakShaving`, starts the battery at SoC 0.45, below the strategy's 0.5 target, and its
  `bess_online` sequence no longer locks the BESS converter in `Vdc` (with the lock all 895
  references would be rejected), so the template shows a recharge (with SoC 0.5 neither strategy
  issued a command); its KPIs change by that cause only (895 accepted references, battery throughput 42.7 kWh, SoC 0.45 to 0.492,
  fuel 17.33 to 26.74 kg over the 15 min). EEMS evidence page `docs/verification/generic_eems.md`
  (was `wp8_generic_eems.md`) on the two paired runs; dt study regenerated.
- KPI book `supply` (WP8; `docs/modules/kpi_book.md`): `blackout` counts unserved power on dead
  islands only; new `saturation` (events, longest and total duration, by bus) counts unserved
  power on energised islands whose balancing set cannot cover the demand; both with
  `duration_s`, `blackout.basis` states the basis (runs without the dead flag: all unserved). The
  report labels both and lists the loads on each affected bus; island shortfalls are not
  attributed to single loads (per-load values are flow reductions of sheddable loads). The
  degraded scale-up (BESS power limit during the ride-through) is now saturation, not blackout.
- Split-side independence documented (`docs/modules/network_balance.md`): one Newton iteration
  solves all islands jointly, so decoupled islands agree to the solver tolerance (at most 0.009 W
  in the split scale-up); a per-island convergence test is planned for v1.1.
- `data/generic/SOURCES.md`: the Ghimire drive chain noted as conservative for MW-class drives;
  the scale-up genset ramp also in genset per unit (0.29 pu/s of 3.5 MVA).
- Canonical unit order (WP8; `docs/modules/network_balance.md`): the network holds its units in
  name order, and the balance, the commit and every sum over units run in that order; the KPI
  book forms its totals over units with `math.fsum`. Results no longer depend on the order of the
  units list in the scenario file: any permutation gives the same KPIs and event log bit for bit
  (new permutation-invariance test over all generic scenarios, units reversed and permuted with a
  fixed seed, 300-step windows). Every tie between units was already resolved by priority and
  name or rejected; until now a permutation changed results at round-off through the summation
  order. Outputs keep the declared order (time-series columns, `unit_info`, report tables, the
  book's per-unit entries, lifecycle events). KPI report of this cause: 23 scenarios, 517 keys;
  largest change of a physical KPI 3.1e-9 relative (conventional AC genset PMS fixtures; most
  1e-12 to 1e-16), residual statistics below the solver tolerance (at most 3.1e-4 W), one solver
  iteration count (`fuel_cell_system_cr`, by 1). Event logs: times, actions, units, order and
  counts identical in all 48 scenarios; the derate `factor` logged at the start of a genset
  offload (the measured share P_0 / P_w) differs at round-off in four scenarios (at most
  2.4e-10 relative). Run time within 1 % (interleaved runs: C1 +0.6 %, C3 -1.5 %, scale-up
  -0.3 %, best of four pairs).
- `BatteryPack` books the charge-efficiency loss (WP8; closes the WP5 known issue): P_int = OCV
  i_eff - P_C with i_eff = eta_c i on charge (was OCV i - P_C), so the battery loss includes
  (1 - eta_c) OCV |i| on charge; new channel `P_eta_c_W`, `P_ocv_W` = OCV i_eff. Only the
  booking changes: SoC, current, terminal power, temperature, SoH, fuel and every flow are
  unchanged. Changed KPIs (12 scenarios with charging; 172 keys): battery stage loss, loss
  total, by-type and shares, loss share of prime, `storage_delta_ocv_kwh` (C2 battery loss
  +0.9976 kWh, C3 +0.9773, C2 with the generic EEMS +1.8387, scale-up EEMS +1.7643, split
  +1.7810). The OCV and SoC bases of the stored energy now agree to the quadrature of the
  start-of-step OCV (C2: 0.9973 kWh before, -3.3e-4 kWh after). `docs/modules/battery_pack.md`,
  `unit_contract.md`, `kpi_book.md`, deviation No. 1.
- Overlays: when a base mapping and the overlay mapping both have a `type` key with different
  values, the overlay mapping replaces the base mapping, as a named item that changes `type`
  already did (WP8; `docs/modules/scenario_schema.md`), for example a `supervisor` with another
  strategy or an `efficiency` model of another kind. Mappings without `type`, or with the same
  `type`, still merge key by key. No earlier overlay merged mappings of different types (KPIs of
  all generic scenarios unchanged).
- Genset PMS offload before stop as a ramp (WP8; PowerSysSim Rev. E Sec. 2.2.6,
  `docs/modules/genset_pms.md`): the derating factor falls linearly from the genset's present
  share P_0 / P_w to 0 over `offload_s`, so the other gensets take the load in equal steps per PMS
  period; until WP7 it stepped to 0 at the stop decision, which needs the remaining gensets to
  take P_0 in one step and contradicts the meaning of `offload_s` (found with the WP8 scale-up
  EEMS case: 1.02 MW offloaded against a 1 MW/s genset ramp, 3.3 kW unserved for one step; the
  base case had 85 kW margin). A requested stop (`method: eems`) starts the ramp from the row of
  its PMS tick. Build warning when the largest output window / `offload_s` exceeds the smallest
  genset ramp. KPIs change in the scenarios with PMS genset stops only (scale-up base, split and
  degraded; conventional AC genset PMS fixtures); WP8 KPI report.
- Generic examples on the v1 models with public data (WP7; deliberate re-capture,
  `docs/verification/wp7_v0_1_to_v1.md`): SST vessel C1 to C3 and the conventional AC baseline
  use the Sørensen et al. (2017) SFOC as a per-unit shape on a 1.1 MW engine (mechanical basis),
  the Ghimire et al. (2022) generator loss, converter curves (AFE efficiency: proxy from Ghimire
  2022 diode-rectifier data; DAB Chen et al. 2023; BESS DC/DC and LV inverter Ghimire), the
  propulsion drive chain applied forward from the electrical profile (0.8 MW stages; drive loss
  287.45 kWh now booked inside the load) and a constant battery ECM from Tran et al. (2021) at
  SOH 92 %, 25 degC, SOC 50 % (242s63p, 1260 Ah). Fuel: C1 768.69 to 905.07 kg, C2 766.70 to
  905.70 kg, C3 765.87 to 906.04 kg, conventional AC 51.03 to 58.96 kg; served load energy
  unchanged; C1 peak 0.989 pu of the 1 MVA genset. The regression snapshot
  `tests/regression/reference/sst_vessel_v1.json` replaces `sst_vessel_v0_1.json` (deleted; v0.1
  values in the difference page); `test_paired_runs.py` re-pinned to the v1 fuel values. The
  fixtures and the R/V Gunnerus example are unchanged (relative tolerance 0).
- Efficiency curves (WP7): the interpolation arrays of `pwl`, `power_csv_si` and
  `current_csv_si` curves are built once (C1 run time -11 %, C3 -9 %); results unchanged
  (relative tolerance 0 on every scenario).
- README: the sweep example uses `scenarios/templates/unit.yaml`.
- `ConstantPowerLoad` follows `reference` actions of the timeline, PMS rules and sequences (WP7;
  it ignored them before and kept `p_w`); the initial reference is `p_w` or the unit
  `reference`; the EEMS forecast keeps `p_w`. The scenario check rejects a negative load
  reference and any reference to `TimeSeriesLoad` and `StochasticHotelLoad` (demand from the
  profile), which were silently ignored; no generic or test scenario sends one.
- A `reference` event (timeline, PMS rule or sequence action, or a unit `reference`) on a
  `TimeSeriesLoad` or `StochasticHotelLoad` is now rejected by the scenario check ("ignores power
  references"); before WP7 it was accepted and had no effect.
- Scenario layout (WP7): `scenarios/templates/` (starting points), `scenarios/examples/`
  (curated cases: `sst_vessel/` C1 to C3, `conventional_ac/`, `gunnerus/`) and
  `tests/fixtures/scenarios/{units,subsystems,systems}/` (development scenarios used by the
  tests) replace `scenarios/generic/`. File contents unchanged; mission-generator and mcsimpy
  bridge specs are named `*.mission.yaml` and sit beside their example
  (`scenarios/templates/load_profile.mission.yaml` was `missions/najjaran_transit_example.yaml`;
  `scenarios/examples/gunnerus/gunnerus_transit.mission.yaml` was
  `missions/mcsimpy_gunnerus_transit.yaml`). Paths in entries below this one are the paths at
  the time of the entry (`scenarios/generic/...`).
- `tools/kpi_snapshot.py` (WP7): by default captures every scenario found by
  `tests/scenario_discovery.py` (templates, examples, fixtures; recursive; `*.mission.yaml`
  skipped); `compare --by-content` pairs a removed and a new scenario with the same file
  SHA-256 as MOVED and compares their KPIs.
- `TimeSeriesLoad` reads its trace with `pyarrow` (WP6). The default import is bit-identical to
  v1.0 on the generic profiles (`tests/unit/test_loads.py`).
- `tools/kpi_snapshot.py` captures `scenarios/generic/{units,subsystems,systems}/*.yaml` by
  default (was `scenarios/generic/**/*.yaml`; same 37 files), so inputs that are not scenarios
  (`missions/`) stay out (WP6).
- Run report (WP5, package review S4) rebuilt on the KPI book: units by category and type from the
  run record (no name matching), power flow per unit with the genset efficiency on the air-gap
  power, sections for fuel and emissions, storage, fuel cells, gensets, supply and compliance,
  PMS (time per state, the state-machine log) and EEMS; event log merged from the timeline,
  EEMS, PMS, state-machine and lifecycle entries; new plots of the PMS and lifecycle states,
  EEMS signals, clipped power and losses per stage.
- KPI book (WP5 (e), corrections of the WP5 (c) definitions): `energy.storage_delta_kwh` and the
  SoC-corrected prime energy use the stored energy on the SoC basis, Q_nom mean(SoH) times the
  integral of the OCV curve from soc_init to the end SoC (the OCV basis, the energy at the OCV
  terminals, is kept as `storage_delta_ocv_kwh`; the two agree to 1e-5 without charging); the FC health used is k_eol(first) -
  k_eol(last) (`k_eol_used`, replacing `dk_eol`, which had the sign of k_eol, 1 at BoL); the
  DC-link deviation covers DC links only (DC buses with a converter port and no producer or
  storage port); the served load energy excludes the unserved power of the balance (loads on a
  dead bus keep their flow, which was counted as served); the fuel energy is n/a without a fuel of
  known LHV (was 0).
- Data paths: a relative path is also resolved against the checkout that holds the package, so
  an overlay outside the repository keeps the `data/generic/...` paths of the scenario it
  extends.
- `ACGeneratorSet.co2_kg_per_kg_fuel` defaults to None (WP5): without `fuel` the factor is 0 as
  before; with `fuel` it is the fuel's C_F.
- Supervisors (WP5): `RuleBasedPmsEems`, `AverageFuelStrategicLoadingPms` and `SocChargePlan`
  are `EemsStrategy` baselines around the unchanged functions (all generic KPIs bit-identical);
  `supervisor_factory.SUPERVISORS` maps the built-in names to these classes. A supervisor
  reference dropped by the PMS role lock is now logged in `events` (`source: eems:view`) and
  returned to the strategy; before, it was only counted. Timeline `pms` commands and EEMS
  requests carry their `source` in the event log.
- Run record `record_version` 2 (WP5): new keys `buses` and `pms_events`, unit `ratings`.
- `io.writers.read_timeseries` reads CSV with `pyarrow.csv` (correctly rounded, float64 for every
  column) instead of pandas with `float_precision` (deprecated in pandas 3; package review S5);
  the run report reads the time series through it.
- Event log (WP4): every timeline entry has `source` and `accepted` (and `reason` when
  rejected); before, only lifecycle entries had `accepted`.
- `FuelCell` and `FcLvdcConv` minimum load after a start (WP4): the floors (`p_min_pu`,
  `i_min_a`, `p_in_min_w`) apply once reached in RUN; after a start through the lifecycle the
  minimum ramps in within the ramps. Units configured to start in RUN start with the floors
  active, so existing scenarios are unchanged. New `FcLvdcConv` build warning when its power ramp
  exceeds the power ramp of the fuel cell on its stack bus.
- Supervisors use `Unit.output_port()` (class default) as the output port; unchanged for all
  existing types and modes.
- Network solver (WP4): an island without a balancing unit takes the exact sum of its port powers
  as slack (zero for a dead island) instead of the Newton variable. The KPI
  `unserved_duration_s` counts a step only when an island's unserved power exceeds
  `slack_tol_pu` times its S_base. Effect on the generic scenarios: `subsystems/fc_bess_lvdc_trip`
  unserved energy 2.1e-10 kWh to 0 and `unserved_duration_s` 60 s to 0;
  `units/genset_droop_sharing` `unserved_duration_s` 30 s to 0 (residue of 2.3e-10 W). All other
  KPIs of the generic scenarios, including the `sst_vessel` snapshot, are unchanged (compared to
  1e-12).
- `FcLvdcConv` (WP4): the build warning for a reverse window (`p_min_pu < 0`) on a stack bus that
  cannot absorb is removed; the transfer clip keeps a reverse request out of the stack.
- `FuelCell` `eta_net` is a fraction, 1000 / (LHV SFC) (D4.2); v0.1 logged the percent form
  3000 / SFC under this name. The v0.1 golden record keeps the percent value; the golden test
  asserts the conversion. `p_max_w` is optional (default `p_rated_w`); `di_max_a_per_s`,
  `v_min_v` and `v_max_v` are optional. The v0.1 parameter set stays valid and reproduces the
  v0.1 golden values. Outside RUN the stack current is 0. Behaviour change: the
  `hours_at_load` damage (v0.1 `lifetime_curve`) accumulates only in RUN; v0.1 accumulated it
  at every step, also at zero load. No effect on the golden values (the v0.1 unit had no
  lifecycle states, so every v0.1 step corresponds to RUN).
- Plant modules moved from `plant_modules/power_*` to
  `plant/{producers,converters,consumers,storage}`; the battery pack is an energy storage device.
- `plant/` holds the plant units on the v1 contract.
- Power sign convention of D4.2 Sec. 6.3 adopted (deviation No. 1): port power positive from the
  bus into the unit, loss closure with the internal power P_int. A load's P_int is -P_useful, the
  useful power leaving the electrical domain: ideal loads have loss 0 (a drive model is planned
  to make the loss the drive loss, WP2). Lifecycle states adopted (deviation No. 6).
- Generic scenarios migrated to schema v1 in place (`scenarios/generic`). `units/dab_reverse.yaml` gets a `PowerSource` in mode `Vdc` on MVDC;
  `subsystems/genset_transformer_afe_dab.yaml` gets DAB `i_lv_max_a` 1300 A (was 700 A, 560 kW
  at 800 V) and an LVDC load of 900 kW (was 1 MW, more than the chain of 1 MW units delivers
  after its losses).
- `RuleBasedPmsEems` and `AverageFuelStrategicLoadingPms` issue commands instead of writing unit
  parameters and read bus demand through the bus roles `lvdc` and `lvac` instead of the literal
  bus names; units are addressed by role only (no default unit names).
- Migration (`tools/migrate_v01.py`): v0.1 battery charging plan to supervisor `SocChargePlan`;
  supervisor bus roles derived from the units, `enabled` defaults to false as in v0.1, the v0.1
  average-fuel modes select `AverageFuelStrategicLoadingPms`; top-level `controls` (not read by
  v0.1) dropped; `FcLvdcConv` modes CP and CV are balancing candidates (they followed the v0.1
  dispatcher setpoint); `FuelCell` CSV references drop `type: csv`; trailing comments of unit
  parameter lines are carried over.
- Command line: `mcpowersimpy-run SCENARIO [--out DIR] [--format parquet|csv]` runs schema v1
  scenarios and writes `run.json` and the time series (v0.1 files: convert with
  `tools/migrate_v01.py`).
- `mcpowersimpy-report` reads v1 run folders (`run.json`, Parquet or CSV) and derives the v0.1
  channel names it uses from the port channels (rework planned for WP5).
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
- `quadratic_loss` efficiency (WP2) is a loss model: in reverse flow the loss is
  a0 + a1 |P| + a2 P^2 at the axis-port power (before: P_B = -eta P_A with
  eta = P / (P + P_loss)), and a0 is drawn at zero transfer (before: eta = 1 at P = 0). Forward
  flow with the axis at the output port is unchanged. No tracked scenario uses `quadratic_loss`;
  the only v0.1 golden case is forward flow and is unchanged.
- `BatteryPack` C-rate limits refer to the nominal capacity q_nom_ah (D4.2 r = I_b / C_nom); WP1
  scaled them with the SoH. Results differ only for soh_init < 1 (no tracked scenario sets it).
- Schema: a `droop` law is still allowed only in mode `droop`, but is no longer required there
  for unit types that derive it from their parameters (`ACGeneratorSet`).
- Scenarios reorganised into `scenarios/generic/{units,subsystems,systems}`; `meta.name` equals
  the file name.
- Generic scenario plant parameters: 1000 kVA dry-type transformer losses from EU Regulation
  548/2014, synthetic 1 MWh battery and 1 MW BESS converter, inverter current limit derived
  from its rating (see `data/generic/SOURCES.md`).
- Dependencies: pandas, matplotlib and pyarrow added. Version 0.9.0.dev0.
- Licence changed from GPL-2.0 to GPL-3.0-or-later.

### Removed
- `docs/verification/wp7_examples.md` (WP9; superseded by `docs/verification/examples.md`) and
  `.git-blame-ignore-revs` (its commit SHA does not survive the history rewrite before the
  public release).
- DeWaTra v0.1 paper content (WP9): the examples `sst_vessel_c2_bess_peak_shaving` and
  `sst_vessel_c3_bess_strategic_loading`; the legacy supervisors `RuleBasedPmsEems` and
  `AverageFuelStrategicLoadingPms` (with the WP8 fuel-rate options), `control/charging.py`,
  `SupervisorView` and the supervisor-function path (`FunctionStrategy`; plugin strategies must
  be `EemsStrategy` subclasses), the KPI `eems.via_view`, the genset fuel basis `p_internal`,
  the v0.1 migration (`config/migrate_v01.py`, `tools/migrate_v01.py`, the v0.1 efficiency and
  SFOC type aliases), the fixtures `systems/sst_vessel_bess_avg_fuel_duration.yaml` and
  `systems/hybrid_bess_support.yaml`, the archive record `dewatra_paper_v0_1.json`, and the
  transition pages `docs/verification/wp7_v0_1_to_v1.md` and `wp5_paired_runs.md`.
- `tests/regression/reference/sst_vessel_v0_1.json` (WP7; replaced by `sst_vessel_v1.json`).
- Scenarios `subsystems/genset_transformer.yaml` and `subsystems/genset_transformer_afe.yaml`
  (WP7): v0.1 smoke chains, strict prefixes of `genset_transformer_afe_dab.yaml`.
- Reading run folders of the v0.1 engine (`summary.json`) in the report (WP5); tag `v0.1-dewatra`
  keeps them.
- The v0.1 engine: load-driven dispatch (`core/dispatch.py`), voltage ownership
  (`core/voltage_ownership.py`), runtime, bus and context classes (`core/runtime.py`,
  `core/buses.py`, `core/context.py`, `core/units.py`), the v0.1 scenario loader and models
  (`config/loader.py`, `config/models.py`), the v0.1 registry (`registry.py`), the output
  adapter (`adapters/`), the v0.1 plant models and supervisors (`legacy/`) and the v0.1 scenario
  files. `tools/migrate_v01.py` converts v0.1 scenario files.
- Empty placeholder modules `core/state_machine.py` (superseded by `core/lifecycle.py`),
  `control/droop.py`, `control/eems.py` and the `kpi` package (planned to be recreated in WP4
  and WP5).
- The DeWaTra paper regression test (`tests/regression/test_dewatra_paper.py`); its reference
  `dewatra_paper_v0_1.json` is kept as an archive record (reproducible from tag
  `v0.1-dewatra`). `sst_vessel_v0_1.json` remains as a behaviour snapshot, re-captured with a
  CHANGELOG entry whenever a deliberate physics change shifts its KPIs
  (`tests/regression/reference/README.md`).
- Project-specific data and scenarios (now kept outside the repository).
- `ConstantPowerSource` (unregistered, could not run); `PowerSource` in mode `P` covers it.
- Duplicate and superseded scenario variants.

### Fixed
- CI (WP8): the check of the tracked fit evidence compares floats within 1e-9 absolute (structure,
  hashes and flags exact); least-squares round-off differs between numpy releases by up to 2e-12
  and failed every CI job on the first push. The test job timeout is 60 min (full suite about
  15 min locally, about twice that on a hosted runner). The in-process CLI tests write `extends`
  with the absolute base path: on the Windows runners the temporary folder (C:) and the checkout
  (D:) are on different drives, where no relative path exists.
- Trace writer (WP7): the sidecar `<stem>.meta.json` is written with LF line endings on every
  platform (was CRLF on Windows), as the CSV.
- README and `docs/modules/cli.md` (WP7): line continuation of the `trace` examples.
- `TimeSeriesLoad` (WP6): non-finite trace values (`nan`, `inf`) were passed silently into the
  demand before WP6; they are now rejected with the file and the row.
- `data/generic/SOURCES.md` (WP6): the third author of OMAE2023-104731 is J. M. K. Godø (title
  page of the paper; was "T. Godø").
- Loads (WP5): `P_unserved_W` is 0 for a load switched off (mode `off`, `standby`) or not running;
  before, a switched-off load reported its full demand as unserved (the engine's unserved KPIs,
  from the network balance, were not affected). A load on a dead bus keeps its demand.
- Network solver (WP4; found in WP3): a follower whose reference sent power into an island that
  cannot absorb it (or drew from one that cannot deliver) was booked as curtailment (unserved
  power) instead of being reduced; now handled by the transfer clip (see Added).
- Run summary (WP4; found in WP3): a dead island no longer books a solver residue as unserved
  power, and residues below the slack tolerance no longer count as unserved time.
- `FuelCellSystem` channels `P_stack_W` (now the converter input p_in(p_out), or the gross
  power for a combined map) and `eta_sys` refer to the step's operating point; before, they used
  the stack voltage after the step's voltage-decay update (relative difference about 1e-8).
- Run report (`reporting/report_run.py`): matplotlib uses the non-interactive `Agg` backend (the
  report only writes files). The default backend could select Tk and fail on a Python
  installation with an incomplete Tcl/Tk (WP3).
- `mcpowersimpy.__version__` is read from the installed package metadata (was "0.0.1").
- `systems/hybrid_bess_support` logs every unit channel at every step on the v1 engine (v0.1
  omitted the battery and converter setpoint channels after t = 6 s).
- `subsystems/bess_split` balances on the v1 engine (routing; v0.1: residual up to 5.5e-3 pu and
  0.006 kWh unserved) and `subsystems/genset_transformer_afe_dab` runs clean with the corrected
  data (v0.1: LVDC residual 0.44 pu, 0.244 kWh unserved); their known-issue entries are removed.
- Case-pack test: scenarios with a physical shortfall are checked for balance and their expected
  unserved energy (listed in the pack's `known_issues.yaml`) instead of being strict xfails.
- Stale scenario paths in the tests.
- Unused imports and variables reported by ruff.
- Overload budget of the AFE and the inverter (WP2): the factor applies in both directions, and
  an exhausted budget locks the overload until it is fully restored (before: one recovery step
  re-enabled a short overload, so the unit alternated between factor and rating).
- `AcTransformer`: the reference temperature of `r_pu` is a parameter (`r_ref_temp_c`, default
  75 °C) instead of being fixed in the code (WP2).

### Known issues

Pre-existing in v0.1.
- `AverageFuelStrategicLoadingPms` evaluates the SFOC curve on the electrical output on the
  generator rating and ignores `fuel_power_basis` and `engine_rated_power_w`; no tracked scenario
  combines it with the mechanical basis (WP5, `docs/modules/sfoc_convex.md`).
- `systems/sst_vessel_bess_avg_fuel_duration`: the duration-based average-fuel rule never
  dispatches the BESS with the generic SFOC curve.

## [0.1.0] - 2026-11-06

Version used for the DeWaTra 2026 paper (local tag `v0.1-dewatra`).
