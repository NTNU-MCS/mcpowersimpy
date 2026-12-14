# Command line

Module: `mcpowersimpy.cli` (with `reporting.report_run`, `reporting.compare`, `config.sweep`,
`loads.mission`, `loads.mcsimpy_bridge`, `verification`). WP5; `trace` WP6; `verify` WP8.

```
mcpowersimpy run SCENARIO [--out DIR] [--format parquet|csv]
mcpowersimpy report RUN_DIR [--recompute-book]
mcpowersimpy verify RUN_DIR [--scenario FILE] [--fit-evidence FILE ...] [--dt-study FILE] [--strict]
mcpowersimpy compare BASE_RUN OPT_RUN [--out DIR] [--weights FILE] [--strict]
mcpowersimpy sweep SCENARIO --set PATH=v1,v2 [--set ...] [--mode grid|zip] [--out DIR]
                   [--jobs N] [--format parquet|csv]
mcpowersimpy trace mission SPEC [--out FILE.csv|FILE.parquet]
mcpowersimpy trace mcsimpy SPEC [--out FILE.csv|FILE.parquet]
mcpowersimpy examples [--copy DIR]
```

SCENARIO, SPEC and `verify --scenario` are file paths or root-qualified references
`@<root>/<path>`: `@mcpowersimpy/examples/...` and `@mcpowersimpy/templates/...` name the
examples and templates shipped with the package, `@<case>/...` the files of an installed case
pack. `mcpowersimpy examples` lists the shipped examples and templates; `--copy DIR` copies them
with their catalogue `README.md` for editing (they keep their `@generic/...` data paths and run
from the new folder).

`python -m mcpowersimpy SCENARIO [--out DIR] [--format ...]` (no subcommand) runs a scenario as
before; `mcpowersimpy-run` and `mcpowersimpy-report` remain as aliases of `run` and `report`.

## run

Validates and runs a schema v1 scenario and writes the run folder: `run.json` (run record with
the KPI book, bus bases, unit ratings and the event logs; `docs/modules/logging.md`) and the time
series (`timeseries.parquet` or `.csv`).

## verify

Forms the verdicts of the D4.2 Ch. 8 "verified" list for a run folder (WP8,
`docs/modules/verification.md`): items 1 sequences, 2 conservation, 3 limits, 4 loss maps,
5 numerics, 6 KPI targets, each PASS, FAIL, PASS (flagged) or N/A with the reasons. Writes
`RUN_DIR/verify.json` and `verify.md`; `report` then adds a verification section. The scenario
is reloaded from the recorded file chain (its LF SHA-256 must equal the run record) or from
`--scenario`; declared outcomes come from its `verification` block. Item 4 reads the fit
evidence (the packaged `share/data/generic/efficiency/fit_evidence.json`, plus the files given with
`--fit-evidence`, for example a case pack's; an entry given twice is an error), item 5 the dt-study record (default `share/verification/dt_study.json`).
Needs the logging profile `standard` or `full` at decimation 1. `--strict`: exit code 1 if the
run is not verified.

## report

Regenerates the report of any v1 run folder in `RUN_DIR/report/`:

| File | Content |
|---|---|
| `kpi_report.md` | run information; D4.2 verification checks (bus residual <= 1e-3 pu, unserved energy, solver convergence, unit flow problems); energy, fuel and emissions; power flow per stage; storage; fuel cells; gensets; supply, grid and compliance (blackout, clipped and curtailed energy, DC-link deviation, ramp violations, reserve, limit flags); PMS (time per state, alarms, timeouts, rejections by source, genset groups); EEMS commands and rejections; costs |
| `power_flow_report.{csv,md}` | one row per unit: energy in and out at its ports, loss, efficiency (genset on the air-gap power), loss share |
| `event_log.{csv,md}` | timeline, EEMS and PMS events, the state-machine log (`pms_events`, source `pms_fsm`) and the lifecycle transitions, merged by time |
| `plots/*.png` | load and supply, storage power and SoC, unit losses, bus residuals, unserved/curtailed/clipped power, bus voltages, active limit flags, cumulative fuel, CO2 and H2, PMS and lifecycle states, EEMS metrics and measured signals, energy summary, loss per stage |

Units are selected by category and type from the run record, never by name (package review
S4). The figures come from the KPI book in `run.json`; a folder without a book (written before
WP5), or `--recompute-book`, recomputes it from the logged channels (`kpi.book.from_run`): exact
for the `full` profile at decimation 1, otherwise marked approximate. Plots use the logged
channels and are skipped when a channel was not logged. A folder without `run.json` is
rejected.

## compare

Paired runs after D4.2 Ch. 8: a baseline and an optimised run under identical loads and limits.
Writes `compare.json`, `compare.md` and `compare.csv` (default folder `OPT_RUN/../compare`):

- gains from the two KPI books (`docs/modules/kpi_book.md`): Gain_energy = 1 - E_opt / E_base on
  the prime energy and on the SoC-corrected prime energy, Gain_fuel, Gain_H2, Gain_CO2,
  Gain_BESS_life = 1 - Aging_opt / Aging_base with Aging = sum of alpha_cyc EFC + alpha_rate
  mean|C| over the batteries, Gain_FC_life = 1 - Degrad_opt / Degrad_base with Degrad = sum of
  beta_v V_decay + beta_j Phi_J over the fuel cells; a gain is n/a when the baseline is 0 or the
  weights are not given (`--weights FILE`, YAML or JSON with `alpha_cyc`, `alpha_rate`,
  `beta_v`, `beta_j`; D4.2 gives no values);
- the health inputs side by side (EFC, mean |C|, throughput, end SoC, SoH change; V_decay,
  Phi_J, voltage drop, k_eol used, H2);
- every numeric KPI of the two books with difference and relative difference (`compare.csv`);
- fairness checks: same dt and steps, load demand equal to 1e-9 relative, same load data files
  (SHA-256 of the consumers' provenance), end SoC per battery (information; the SoC-corrected
  energy gain accounts for it). A failed check is a warning in `compare.md`; `--strict` turns it
  into exit code 2.

The gains depend only on the books, so the table regenerated from the run folders equals the
gains formed from the in-memory run summaries bit for bit (`tests/system/test_paired_runs.py`).

## sweep

Varies dotted paths of the merged scenario document; list items with a `name` (buses, ties,
units, genset groups) are addressed by name, as in overlays:

```
mcpowersimpy sweep @mcpowersimpy/examples/sst_vessel/sst_vessel_eems.yaml \
    --set supervisor.config.shaving.start_pu=0.75,0.8 --set runtime.dt_s=1,2 --jobs 4
```

Values are YAML scalars. `grid` runs every combination, `zip` pairs the i-th values. Each case is
validated, run and written to `OUT/case_<i>/` with `case.json` (its settings); `sweep.json` and
`sweep.csv` collect the settings and the flattened run KPIs (including the book) of every case.
A failing case is reported with its error and the sweep continues (exit code 1).

## trace

Generates a load trace in the trace format (`docs/modules/load_traces.md`): the data file and
its sidecar `<stem>.meta.json`, which holds the generator's full input. `trace mission` reads a
mission spec (`docs/modules/mission_generator.md`) and writes the shaft power trace (default
`outputs/traces/<name>.csv`; `.parquet` by extension):

```
mcpowersimpy trace mission @mcpowersimpy/templates/load_profile.mission.yaml \
    --out outputs/traces/transit.csv
```

`trace mcsimpy` runs the offline mcsimpy bridge (`docs/modules/mcsimpy_bridge.md`; needs
`pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3`) and writes the shaft power
trace of an R/V Gunnerus speed mission:

```
mcpowersimpy trace mcsimpy @mcpowersimpy/examples/gunnerus/gunnerus_transit.mission.yaml \
    --out outputs/traces/gunnerus.csv
```

## reports

`mcpowersimpy reports [ROOT ...] [--out DIR] [--jobs N] [--page FILE] [--only NAME ...]`
(`reporting.batch`): for every scenario of the roots (folders or `@<root>/<path>`; default the
packaged examples and templates) `run`, `verify` and `report`, each in its own process, then
`compare` for the paired runs present (`sst_vessel` vs `sst_vessel_eems`, `scale_up` vs
`scale_up_eems`). Writes `summary.md` (verdict table; appended to `$GITHUB_STEP_SUMMARY` when
set) and, with `--page`, a verification page (`docs/verification/examples.md`). Exit code 1 if a
scenario is not verified or a step fails. `tools/ci_reports.py` is a wrapper; a case pack runs
`mcpowersimpy reports @<case>/scenarios`.

## snapshot

`mcpowersimpy snapshot capture [ROOT ...] --out FILE [--jobs N]` (`reporting.snapshot`) runs every
scenario of the roots and stores per scenario label (`<root as written>/<relative path>`) the file
SHA-256 and every KPI at full precision; `mcpowersimpy snapshot compare OLD NEW [--rel R]
[--abs A] [--by-content] [--map OLD=NEW ...]` lists every changed, new and removed key, new,
removed and moved scenarios and errors (exit code 1 if a KPI changed or was removed). A case pack
compares its snapshot between two public releases before it raises its pin. The repository tool
`tools/kpi_snapshot.py` uses the same functions with repository paths as labels and the regression
KPIs of the test suite.

## Data paths

A data path is resolved as `@<root>/...` (data roots), absolute, relative to the scenario file,
relative to the repository above it, and finally relative to the checkout that holds the package,
so an overlay outside the repository that extends a repository scenario keeps its
`share/data/generic/...` paths.

## Verification

`tests/system/test_cli_smoke.py` (run, CSV and Parquet, `pms_events` and bus bases),
`tests/system/test_paired_runs.py` (`sst_vessel` and `sst_vessel_eems` through `run` and
`compare`, gains equal to the
in-memory gains bit for bit, fair pair; short and full missions), `tests/system/test_cli_tools.py`
(sweep grid and zip, failing case, an unfair pair with `--strict`, report with a recomputed book),
`tests/unit/test_trace_format.py` (`trace mission`), `tests/system/test_mcsimpy_regen.py`
(`trace mcsimpy`, skipped without mcsimpy), `tests/integration/test_package_roots.py` (`@<root>` arguments,
`examples`, `reports`, `snapshot`), `tests/system/test_case_pack_template.py` (the case-pack
template through `run` and `verify --strict`).
