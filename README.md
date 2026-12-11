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
# timeseries.parquet (--format csv for CSV; v0.1 scenario files: tools/migrate_v01.py)
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c1_no_bess.yaml --out outputs/c1

# D4.2 Ch. 8 verdicts (items 1 to 6) of that run folder: verify.json, verify.md
mcpowersimpy verify outputs/c1

# Report (KPI book, power flow, event log, plots, verification) of that run folder
mcpowersimpy report outputs/c1

# Paired runs (D4.2 Ch. 8): baseline vs compared strategy, gains and fairness checks
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c2_bess_peak_shaving.yaml --out outputs/c2
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c3_bess_strategic_loading.yaml --out outputs/c3
mcpowersimpy compare outputs/c2 outputs/c3 --out outputs/c2_vs_c3

# Parameter sweep
mcpowersimpy sweep scenarios/templates/unit.yaml \
    --set units.hotel_load.params.p_w=5000,20000 --out outputs/sweep

# Shaft power trace of a segmented mission (imported by TimeSeriesLoad, quantity: shaft_power)
mcpowersimpy trace mission scenarios/templates/load_profile.mission.yaml \
    --out outputs/traces/transit.csv

# Shaft power trace of an R/V Gunnerus mission with mcsimpy (optional; install with
# pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3)
mcpowersimpy trace mcsimpy scenarios/examples/gunnerus/gunnerus_transit.mission.yaml \
    --out outputs/traces/gunnerus.csv
```

## Repository layout

```
src/mcpowersimpy/
  core/        unit contract, lifecycle, network topology and balance, engine, timebase
  plant/       producers/, converters/, consumers/, storage/
  control/     supervisory (PMS/EEMS) strategies and their command interface
  config/      scenario schema v1, overlays, network build, v0.1 migration
  io/          columnar time series, Parquet and CSV writers, run record, load trace reader
  loads/       load trace writer and generators (segmented mission, offline mcsimpy bridge)
  reporting/   plots and KPI report
scenarios/
  templates/   annotated starting points: unit, subsystem, system, mission, mission-generator
               spec
  examples/    curated, documented cases (generic SST vessel C1 to C3, conventional AC, SST
               GFM/GFL sequences, R/V Gunnerus transit, two-sided scale-up exemplar);
               `*.mission.yaml` files are specs for
               `mcpowersimpy trace` (not scenarios); catalogue in scenarios/README.md
data/generic/  public or synthetic data; provenance in data/generic/SOURCES.md
tests/         unit/, integration/, system/, regression/; fixtures/scenarios/ holds the
               development scenarios used by the tests (not user-facing)
```

## Tests

| Tier | Content |
|---|---|
| `tests/unit` | One unit: registry, single-unit scenarios |
| `tests/integration` | Two to four units: bus balance and loss closure |
| `tests/system` | Complete scenarios and the command line interface |
| `tests/regression` | Behaviour snapshot of the SST vessel examples C1 to C3 (0.1 % tolerance) |

Every scenario test checks that all logged channels are finite, every bus residual is at most
1e-3 pu, every unit loss is non-negative and no load is left unserved, except where a scenario
declares an intended shortfall, trip or timeout (its `verification` block, or the test states
the expected value). Every generic scenario closes its energy balance on the terminal and the
SoC basis and gives the same results under any order of its units list. The examples and
templates pass `mcpowersimpy verify` (D4.2 Ch. 8 "verified" list). Markers: `slow` (long
missions, a few minutes in total) and `case_pack` (tests that need project data kept outside
the public repository; skipped when absent).

## Data policy

`data/generic/` contains public data with references, or synthetic data where no public source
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
