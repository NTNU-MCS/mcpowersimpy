# mcpowersimpy

mcpowersimpy is a generic, transparent, system-level simulator of hybrid ship power systems,
written in Python. Systems are described as scenario files (YAML): buses, units (power
producers, power converters, power consumers and energy storage devices), control and
supervisory strategies, and load profiles. A run produces bus balances, per-unit losses, fuel,
emissions and storage KPIs with a recorded provenance of all input data.

Status: `0.9.0.dev0`, under development towards v1.0. Interfaces may change.

## Install

Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Quickstart

```bash
# Run the fast test tiers (plain `pytest -q` also runs the slow regression missions)
pytest -q -m "not slow"

# Run a 6 h generic SST vessel mission and write run.json (with the KPI book) and
# timeseries.parquet (--format csv for CSV)
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel.yaml --out outputs/sst_vessel

# D4.2 Ch. 8 verdicts (items 1 to 6) of that run folder: verify.json, verify.md
mcpowersimpy verify outputs/sst_vessel

# Report (KPI book, power flow, event log, plots, verification) of that run folder
mcpowersimpy report outputs/sst_vessel

# Paired runs (D4.2 Ch. 8): baseline vs compared strategy, gains and fairness checks
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel_eems.yaml --out outputs/sst_vessel_eems
mcpowersimpy compare outputs/sst_vessel outputs/sst_vessel_eems --out outputs/sst_vessel_pair

# Parameter sweep
mcpowersimpy sweep @mcpowersimpy/templates/unit.yaml \
    --set units.hotel_load.params.p_w=5000,20000 --out outputs/sweep

# Shaft power trace of a segmented mission (imported by TimeSeriesLoad, quantity: shaft_power)
mcpowersimpy trace mission @mcpowersimpy/templates/load_profile.mission.yaml \
    --out outputs/traces/transit.csv

# Shaft power trace of an R/V Gunnerus mission with mcsimpy (optional; install with
# pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3)
mcpowersimpy trace mcsimpy @mcpowersimpy/examples/gunnerus/gunnerus_transit.mission.yaml \
    --out outputs/traces/gunnerus.csv
```

## Repository layout

```
src/mcpowersimpy/
  core/        unit contract, lifecycle, network topology and balance, engine, timebase
  plant/       producers/, converters/, consumers/, storage/
  control/     supervisory (PMS/EEMS) strategies and their command interface
  config/      scenario schema v1, overlays, network build
  io/          columnar time series, Parquet and CSV writers, run record, load trace reader
  loads/       load trace writer and generators (segmented mission, offline mcsimpy bridge)
  reporting/   plots and KPI report
  share/       package data, data root @mcpowersimpy/ (shipped in the wheel):
    templates/     annotated starting points: unit, subsystem, system, mission,
                   mission-generator spec
    examples/      curated, documented cases (generic SST vessel without and with EEMS,
                   conventional AC, SST GFM/GFL sequences, R/V Gunnerus transit, two-sided
                   scale-up exemplar); `*.mission.yaml` files are specs for `mcpowersimpy trace`
                   (not scenarios); catalogue in share/README.md
    data/generic/  generic data (data root @generic/); provenance in SOURCES.md
    verification/  dt-study record read by `mcpowersimpy verify`
tests/         unit/, integration/, system/, regression/; fixtures/scenarios/ and fixtures/data/
               hold the development scenarios and synthetic test data (not shipped)
```

## Tests

| Tier | Content |
|---|---|
| `tests/unit` | One unit: registry, single-unit scenarios |
| `tests/integration` | Two to four units: bus balance and loss closure |
| `tests/system` | Complete scenarios and the command line interface |
| `tests/regression` | Behaviour snapshot of the SST vessel examples (0.1 % tolerance) |

Every scenario test checks that all logged channels are finite, every bus residual is at most
1e-3 pu, every unit loss is non-negative and no load is left unserved, except where a scenario
declares an intended shortfall, trip or timeout (its `verification` block, or the test states
the expected value). Every generic scenario closes its energy balance on the terminal and the
SoC basis and gives the same results under any order of its units list. The examples and
templates pass `mcpowersimpy verify` (D4.2 Ch. 8 "verified" list). Markers: `slow` (long
missions, a few minutes in total) and `case_pack` (tests that need project data kept outside
the public repository; skipped when absent).

## Data policy

`share/data/generic/` contains public data with references, or synthetic data where no public source
exists. Project case packs (scenarios and data of specific projects) are kept outside the public
repository and are loaded from git-ignored folders when present.

## Citation

If you use mcpowersimpy, please cite:

S. Sakhrieh and R. Skjetne, "Modular Scenario-Driven Simulator for Hybrid-Electric Ship Power
Systems", DeWaTra 2026.

## Acknowledgement

mcpowersimpy is developed at the Norwegian University of Science and Technology (NTNU),
Department of Marine Technology, within the EU project STEESMAT.

## License

GNU General Public License v3.0 or later. See [LICENSE](LICENSE).
