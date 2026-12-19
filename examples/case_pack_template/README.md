# Case-pack template: how to build your own case pack

A case pack holds the data and scenarios of a specific project (a configured simulator) in its own
package and repository. It depends on the public `mcpowersimpy` package and adds no copy of the
simulator code. This folder is a complete, runnable template; the design is described in
`docs/case_packs.md`.

```
case_pack_template/
  pyproject.toml                       distribution name, pin "mcpowersimpy >=1.0,<1.1",
                                       data-root entry point, package data
  src/mcpowersimpy_casepack_example/
    __init__.py                        data_root(), scenarios_root() (and an optional plugin)
    data/example_sfoc.csv              data of the case (here a synthetic SFOC shape)
    scenarios/sst_vessel_custom.yaml   scenario extending a public example
  tests/test_verify.py                 every scenario passes `mcpowersimpy verify --strict`
  .github/workflows/ci.yml             CI template for the pack's repository
```

## Steps

1. **Copy and rename.** Copy this folder to a new repository. Rename the distribution
   (`mcpowersimpy-<case>`), the import package and the data root (`casepack_example` in the
   entry point `[project.entry-points."mcpowersimpy.data_roots"]`).
2. **Pin the public release.** Keep the dependency in the form `mcpowersimpy >=1.0,<1.1`: the pack
   runs on the 1.0 releases it was verified with. Raise the pin for a new public release only
   after the pack's KPI snapshot was compared with the previous one and every change was
   explained (`mcpowersimpy snapshot capture @<root>/scenarios --out FILE`, then
   `mcpowersimpy snapshot compare OLD NEW`).
3. **Add the data.** Put component data (efficiency curves, OCV, SFOC, load profiles) under
   `data/` and address them as `"@<root>/data/<file>"` in the scenarios (quoted: YAML reserves `@`
   at the start of a plain value). Record the source and the terms of use of every file in the
   pack.
4. **Write the scenarios.** Extend a public example and change only what the case needs:
   `extends: "@mcpowersimpy/examples/sst_sequences/sst_gfm_sequence.yaml"`, then the units, buses,
   windows and timers of the case (named lists merge by name; a mapping with another `type`
   replaces the base mapping; `docs/modules/scenario_schema.md`). The public examples are listed
   by `mcpowersimpy examples`.
5. **Declare intended outcomes.** Intended trips, alarms, timeouts and shortfalls go into the
   scenario's `verification` block (`expected_alarms`, `expected_timeouts`,
   `expected_unserved_kwh`, `expected_curtailed_kwh`, `rel_tol`, `note`), so that verify accepts
   them.
6. **Verify.** Install the pack (`pip install .`, not editable for the release check) and run the
   tests: `python -m pytest`. Every scenario must pass `mcpowersimpy verify --strict`. With
   vendor efficiency curves, write the pack's fit evidence (`tools/fit_loss.py --manifest`) and
   pass it to verify (`--fit-evidence`). A time-step study of the pack's scenarios:
   `python tools/dt_study.py --root @<root>/scenarios --json FILE --md FILE` in a checkout of
   mcpowersimpy, then `mcpowersimpy verify RUN --dt-study FILE`.
7. **CI.** Copy `.github/workflows/ci.yml` to the pack's repository and set the release tag it
   installs (`REF`, within the pin of step 2).

Try the template here: `pip install examples/case_pack_template`, then
`python -m pytest examples/case_pack_template/tests` or
`mcpowersimpy run @casepack_example/scenarios/sst_vessel_custom.yaml --out outputs/custom`.

## Licence

Data and scenario files are not code and keep the terms agreed with their owners; state them in
the pack's README. Code in a pack (strategies, unit types, such as `HoldSoc` here) links against
mcpowersimpy (GPL-3.0-or-later) and becomes GPL-bound when shared outside the organisation that
holds the pack; such code belongs in the public package or in a separately licensed plugin whose
licence is decided before it is shared.
