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

# Run a 6 h generic SST vessel mission and write summary.json and timeseries.csv
# (schema v1 scenario: v1 engine; --engine v0.1 runs the legacy engine on v0.1 files)
mcpowersimpy-run scenarios/generic/systems/sst_vessel_c1_no_bess.yaml --out outputs/c1

# Generate plots and a KPI report for that run
mcpowersimpy-report outputs/c1
```

## Repository layout

```
src/mcpowersimpy/
  core/        unit contract, lifecycle, network balance, v1 engine and timebase
               (v0.1: runtime, buses, dispatch)
  plant/       producers/, converters/, consumers/, storage/
  control/     supervisory (PMS/EEMS) strategies and their command interface
  config/      scenario schema v1, overlays, network build, v0.1 migration
  legacy/      v0.1 plant models and supervisors (until the v0.1 engine is removed)
  adapters/    output export
  reporting/   plots and KPI report
scenarios/generic/   schema v1 scenarios
  units/       one unit between ideal source and load
  subsystems/  two to four units
  systems/     complete systems, including the generic SST vessel cases C1 to C3
scenarios/legacy_v01/generic/  the v0.1 originals (parity and reference checks)
data/generic/  public or synthetic data; provenance in data/generic/SOURCES.md
tests/         unit/, integration/, system/, regression/
```

## Tests

| Tier | Content |
|---|---|
| `tests/unit` | One unit: registry, single-unit scenarios |
| `tests/integration` | Two to four units: bus balance and loss closure |
| `tests/system` | Complete scenarios and the command line interface |
| `tests/regression` | Fixed KPIs of reference missions (0.1 % tolerance) |

Every scenario test checks that all logged channels are finite, every bus residual is at most
1e-3 pu, every unit loss is non-negative and no load is left unserved. Markers: `slow` (long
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
