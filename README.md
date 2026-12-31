# mcpowersimpy

mcpowersimpy is a generic, transparent, system-level simulator of hybrid ship power systems,
written in Python. Systems are described as scenario files (YAML): buses, units (power
producers, power converters, power consumers and energy storage devices), the power management
system (PMS), the energy and emission management system (EEMS) and load profiles. A run produces bus
balances, per-unit losses, fuel, emissions and storage KPIs with a recorded provenance of all
input data, and every run can be verified against a "verification" list.

Version 1.0. Documentation:
[docs/README.md](https://github.com/NTNU-MCS/mcpowersimpy/blob/main/docs/README.md) (index) and the
[user guide](https://github.com/NTNU-MCS/mcpowersimpy/blob/main/docs/user_guide.md).

## Install

Python 3.10 or newer. From the release tag on GitHub:

```bash
python -m pip install "mcpowersimpy @ git+https://github.com/NTNU-MCS/mcpowersimpy@v1.0"
```

For development, from a checkout, with the tested library versions:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]" -c constraints/py3.12.txt   # py3.10.txt on Python 3.10
```

The constraints files ([constraints/](https://github.com/NTNU-MCS/mcpowersimpy/tree/main/constraints)) list the library versions
that CI tests with.

## Quickstart

The provided examples and templates are part of the package (data root `@mcpowersimpy/`), so they run from any folder:

```bash
mcpowersimpy examples                    # list them; --copy DIR copies them for editing

# 6 h generic SST vessel mission: run.json (with KPI book) and timeseries.parquet
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel.yaml --out outputs/sst_vessel

# Verification list: verdicts (items 1 to 6) of that run folder: verify.json, verify.md
mcpowersimpy verify outputs/sst_vessel

# Report (KPI book, power flow, event log, plots, verification)
mcpowersimpy report outputs/sst_vessel

# Paired runs: compare two runs (for example the baseline and the generic rule-based EEMS) with gains and fairness checks
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel_eems.yaml --out outputs/sst_vessel_eems
mcpowersimpy compare outputs/sst_vessel outputs/sst_vessel_eems --out outputs/sst_vessel_pair

# Every example and template: run, verify, report and paired compares
mcpowersimpy reports --out outputs/reports

# Parameter sweep
mcpowersimpy sweep @mcpowersimpy/templates/unit.yaml \
    --set units.hotel_load.params.p_w=5000,20000 --out outputs/sweep

# Shaft power trace of a segmented mission (imported by TimeSeriesLoad, quantity: shaft_power)
mcpowersimpy trace mission @mcpowersimpy/templates/load_profile.mission.yaml \
    --out outputs/traces/transit.csv
```

An R/V Gunnerus trace can be regenerated with the sister package mcsimpy
(`pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3`;
`mcpowersimpy trace mcsimpy @mcpowersimpy/examples/gunnerus/gunnerus_transit.mission.yaml`).

## Repository layout

```
src/mcpowersimpy/
  core/          unit contract, lifecycle, network topology and balance, engine, time base,
                 data roots
  plant/         producers/, converters/, consumers/, storage/
  control/       PMS state machine and genset PMS, EEMS API, built-in strategies
  config/        scenario schema v1, overlays, scenario discovery
  io/, loads/    time series, run record, load traces, mission generator, mcsimpy bridge
  kpi/           KPI book, fuels and emission factors
  reporting/     report, compare, sweep, batch reports, KPI snapshots
  verification/  D4.2 Ch. 8 verdicts, fit evidence, dt-study record
  share/         shipped with the package (data root @mcpowersimpy/):
    examples/      provided, documented cases (generic SST vessel without and with EEMS,
                   conventional AC baseline, SST GFM/GFL sequences, R/V Gunnerus transit,
                   two-sided scale-up exemplar with a degraded configuration and a BESS
                   ride-through); catalog in share/README.md
    templates/     annotated starting points (unit, subsystem, system, mission, mission spec)
    data/generic/  generic data (data root @generic/); provenance in SOURCES.md
    verification/  dt-study record read by `mcpowersimpy verify`
examples/case_pack_template/   template for a project case pack (separate package)
tests/           unit/, integration/, system/, regression/; fixtures/ (scenarios and synthetic
                 test data, not shipped)
tools/           repository tools (KPI snapshots with regression KPIs, dt study, loss fits)
docs/            module pages, verification records, deviations from D4.2, case packs
constraints/     tested library versions
```

## Tests

| Tier | Content |
|---|---|
| `tests/unit` | One unit: equations, sign, losses, limits, registry, schema |
| `tests/integration` | Two to four units: bus balance and loss closure; EEMS and PMS |
| `tests/system` | Complete scenarios, the examples, the command line and the case-pack template |
| `tests/regression` | Behavior snapshot of the SST vessel examples (0.1 % tolerance) |

Every scenario test checks that all logged channels are finite, every bus residual is at most
1e-3 pu, every unit loss is non-negative and no load is left unserved, except where a scenario
declares an intended shortfall, trip or timeout in its `verification` block. Every generic
scenario closes its energy balance on the terminal and the SoC basis and gives the same results
under any order of its units list. The examples and templates pass `mcpowersimpy verify`. Marker
`slow`: long missions (a few minutes in total; `pytest -m "not slow"` skips them).

## Data and case packs

`src/mcpowersimpy/share/data/generic/` contains data from public sources with the values cited,
or synthetic data labeled as such
([SOURCES.md](https://github.com/NTNU-MCS/mcpowersimpy/blob/main/src/mcpowersimpy/share/data/generic/SOURCES.md)).
Project data and scenarios (configured simulators of a specific project) belong in a separate
case pack that depends on this package
([docs/case_packs.md](https://github.com/NTNU-MCS/mcpowersimpy/blob/main/docs/case_packs.md),
template
[examples/case_pack_template/](https://github.com/NTNU-MCS/mcpowersimpy/tree/main/examples/case_pack_template)).

## Citation

Please cite the software ([CITATION.cff](https://github.com/NTNU-MCS/mcpowersimpy/blob/main/CITATION.cff)):
S. Sakhrieh, C. Kamizoulis, M. Zadeh and R. Skjetne, "mcpowersimpy: a generic, transparent
system-level simulator of hybrid ship power systems", version 1.0, 2026. The earlier version of
the simulator is described in S. Sakhrieh and R. Skjetne, "Modular Scenario-Driven Simulator for
Hybrid-Electric Ship Power Systems", in Proceedings of the 1st International Conference on
Decarbonising Waterborne Transportation (DEWATRA 2026).

## Acknowledgement

mcpowersimpy is developed at the Norwegian University of Science and Technology (NTNU),
Department of Marine Technology, within the Horizon Europe project STEESMAT, grant agreement
No. 101192740.

Co-funded by the European Union. Views and opinions expressed are however those of the author(s)
only and do not necessarily reflect those of the European Union or CINEA. Neither the European
Union nor the granting authority can be held responsible for them.

## License

GNU General Public License v3.0 or later. See
[LICENSE](https://github.com/NTNU-MCS/mcpowersimpy/blob/main/LICENSE).
