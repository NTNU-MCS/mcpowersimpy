# User guide

This guide takes a new user from the installation to a verified paired run and a scenario of
their own. The module pages ([docs index](README.md)) give the equations and parameters.

## 1. Install

```bash
python -m pip install "mcpowersimpy @ git+https://github.com/NTNU-MCS/mcpowersimpy@v1.0"
mcpowersimpy examples          # the examples and templates shipped with the package
```

Python 3.10 or newer; the package is installed from the release tag on GitHub. The library versions that CI tests with are listed in `constraints/`
(`python -m pip install ... -c constraints/py3.12.txt`).

## 2. Run an example

```bash
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel.yaml --out outputs/sst_vessel
mcpowersimpy report outputs/sst_vessel
```

`@mcpowersimpy/...` names a file shipped with the package, so the command works from any
folder. The run folder holds `run.json` (run record: scenario, provenance and SHA-256 of every
data file, bus bases, unit ratings, event logs and the KPI book) and the time series
(`timeseries.parquet`, or CSV with `--format csv`); `report/` holds the KPI report and the plots
([logging](modules/logging.md), [KPI book](modules/kpi_book.md)).

## 3. Verify a run

```bash
mcpowersimpy verify outputs/sst_vessel
```

The verdicts follow the D4.2 Ch. 8 "verified" list: 1 sequences, 2 conservation (bus residuals,
loss closure, energy closure on the terminal and the SoC basis), 3 limits, 4 loss maps (against
the fit evidence of the efficiency data), 5 numerics (with the time-step study) and 6 KPI targets.
Each item is PASS, FAIL, PASS (flagged) or N/A with its reasons in `verify.md`
([verification](modules/verification.md)). `mcpowersimpy reports` runs, verifies and reports
every example and template in one command.

## 4. Compare two strategies

```bash
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel_eems.yaml --out outputs/sst_vessel_eems
mcpowersimpy compare outputs/sst_vessel outputs/sst_vessel_eems --out outputs/pair
```

`compare` checks that the pair is fair (same time base, same load demand and load data files)
and reports the D4.2 Ch. 8 gains (energy, also SoC-corrected, fuel, CO2, BESS and fuel-cell
lifetime proxies) and every KPI of the two books ([command line](modules/cli.md)). The generic
rule-based EEMS of this pair is discussed in [generic EEMS](verification/generic_eems.md).

## 5. Write a scenario

Copy the closest template and edit it:

```bash
mcpowersimpy examples --copy my_study
```

A scenario lists `buses` (with their bases), `units` (type, ports, mode, parameters), optional
`ties`, `pms` (permissives, sequences, genset PMS), `supervisor` (the EEMS strategy), a `timeline`
of events, `kpi`, `logging` and `verification` blocks ([scenario schema](modules/scenario_schema.md)).
The schema is strict: unknown keys and non-finite numbers are rejected.

Two ways to change an existing scenario without copying it:

- **Overlay**: `extends: "@mcpowersimpy/examples/sst_vessel/sst_vessel.yaml"` and only the fields
  that change; units, buses and ties merge by name, and a mapping with another `type` replaces the
  base mapping.
- **Sweep**: `mcpowersimpy sweep FILE --set units.<name>.params.<key>=a,b --out DIR`.

Data files are named relative to the scenario, or through a data root: `"@generic/..."` for the
generic data of the package (`share/data/generic/SOURCES.md` lists every file with its source).

## 6. Units, PMS and EEMS

- Units follow one contract: port power positive from the bus into the unit, loss = sum of port
  powers + internal source power >= 0 ([unit contract](modules/unit_contract.md)); the network
  balance assigns each bus to its balancing units by control mode
  ([network balance](modules/network_balance.md)).
- The PMS runs start and stop sequences given as scenario data, with permissives, interlocks and
  timeouts, and starts and stops gensets by load ([PMS](modules/pms_fsm.md),
  [genset PMS](modules/genset_pms.md)).
- The EEMS is a strategy class on the EEMS API 1.0 (observation, forecast, plan, references with
  command results, PMS requests); built in are `GensetPeakShaving` and `SocChargePlan`, and new
  strategies come as plugins through entry points ([EEMS API](modules/eems_api.md)).

## 7. Load profiles from outside

Load traces (electrical power, shaft power, or shaft torque and speed) are imported by
`TimeSeriesLoad` through a drive chain ([load traces](modules/load_traces.md)); a segmented
mission generator writes shaft power traces (`mcpowersimpy trace mission`,
[mission generator](modules/mission_generator.md)), and an optional bridge to mcsimpy writes the
trace of an R/V Gunnerus mission ([mcsimpy bridge](modules/mcsimpy_bridge.md)).

## 8. Project data: case packs

Data and scenarios of a specific project stay out of this package. They go into a case pack: a
small package that registers a data root and whose scenarios extend the public examples
([case packs](case_packs.md); template and step-by-step guide in
`examples/case_pack_template/`).

## 9. Reproducibility

Every run records the package and library versions, the scenario chain and the SHA-256 of every
data file. `mcpowersimpy snapshot capture ROOT --out FILE` stores every KPI of a set of scenarios
at full precision and `mcpowersimpy snapshot compare OLD NEW` lists every change, for example
between two releases. The behaviour of the examples is fixed by the regression tests and the
verification records in `docs/verification/`.
