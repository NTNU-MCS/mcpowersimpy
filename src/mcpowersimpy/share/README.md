# Scenarios

The examples and templates are shipped with the package (data root `@mcpowersimpy/`): run them
as `@mcpowersimpy/examples/...` from any folder, list them with `mcpowersimpy examples` and copy
them for editing with `mcpowersimpy examples --copy DIR`.

A scenario is a YAML file (schema v1, `docs/modules/scenario_schema.md`) that describes buses,
units, control and loads; `meta.name` equals the file name. Files ending in `.mission.yaml` are
mission-generator specs for `mcpowersimpy trace`, not scenarios.

| Folder | Content |
|---|---|
| `templates/` | Annotated starting points on short horizons, all runnable |
| `examples/` | Curated, documented cases with a README per folder |

Development scenarios used by the tests live in `tests/fixtures/scenarios/` and are not part of
this catalogue.

## Templates

| File | What it shows |
|---|---|
| `templates/unit.yaml` | One unit under test between an ideal source and a load; a load reference step |
| `templates/subsystem.yaml` | LVDC hub: DAB and BESS converter sharing LVDC by `balance_priority`, LV inverter, hotel load |
| `templates/system.yaml` | Complete SST system (as example `sst_vessel`) on 15 min |
| `templates/mission.yaml` | Mission: shaft power trace through a drive chain, PMS sequence that brings the BESS online, EEMS strategy by its registered name |
| `templates/load_profile.mission.yaml` | Mission-generator spec (segments, power model) for `mcpowersimpy trace mission` |

## Examples

| Folder | Scenarios |
|---|---|
| `examples/sst_vessel/` | Generic SST vessel, 6 h: without BESS (`sst_vessel`) and with an LVDC BESS and the generic rule-based EEMS (`sst_vessel_eems`) |
| `examples/conventional_ac/` | Conventional diesel-electric AC baseline, 30 min |
| `examples/sst_sequences/` | SST chain started and stopped by the PMS in grid-forming and grid-following mode (D4.2 Tables 2 and 3) |
| `examples/gunnerus/` | R/V Gunnerus transit from an offline mcsimpy shaft power trace |
| `examples/scale_up/` | Two-sided 10 to 15 MW class exemplar, 3 h multi-mode mission: base (MVAC and LVDC ties closed), split, degraded (AFE trip, BESS ride-through, MVDC tie closed by the PMS), base and split with the generic rule-based EEMS |

All examples and templates use the v1 models with public or synthetic data; the data, their
provenance and the sizing rules are listed in `share/data/generic/SOURCES.md` (section "v1 generic
examples"). Each one is verified (`docs/verification/examples.md`).

## Running

```bash
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel.yaml --out outputs/sst_vessel
mcpowersimpy report outputs/sst_vessel
```

## Starting a new scenario

Copy the closest template, give it a new file name and set `meta.name` to that name, then change
buses, units and parameters. A scenario can also extend another file and change only some fields
(`extends:` with named lists merged by name, for a packaged file root-qualified as
`extends: "@mcpowersimpy/examples/..."`; `docs/modules/scenario_schema.md`). Record the
source of every non-placeholder parameter.
