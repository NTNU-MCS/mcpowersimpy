# Case packs in a separate repository

A project case pack (configured simulators of a project: component data, test plans as
configuration, project scenarios) lives in its own repository and depends on the public
`mcpowersimpy` package. This page describes its layout, version pin, data root, how its
scenarios extend the public examples, its tests and CI, and the interface the public package
offers for it. A complete, runnable template with a step-by-step guide is
`examples/case_pack_template/` (its `README.md`: "How to build your own case pack").

## Scope and license

The pack holds data and scenarios, plus the minimal registration of its data root (one entry
point). Code stays out of it: plugins, strategies or unit types written against `mcpowersimpy`
(GPL-3.0-or-later) are derived works and become GPL-bound when they are shared outside the
organization that holds the case pack. Such code belongs in the public package, or in a separately
licensed plugin whose license is decided before it is shared. Data and scenario files are not code
and keep the terms agreed with the data owners.

## Layout

```
<case>-casepack/
  pyproject.toml          name "mcpowersimpy-<case>"; dependency "mcpowersimpy >=1.0,<1.1";
                          entry point [project.entry-points."mcpowersimpy.data_roots"]
                          <case> = "<pkg>:data_root"; package data data/**, scenarios/**
  src/<pkg>/__init__.py   data_root() (the package folder) and scenarios_root()
  src/<pkg>/data/         component data, OCV and efficiency curves, load profiles
  src/<pkg>/scenarios/    project scenarios; declared outcomes in each scenario's
                          `verification` block
  calibration/            fit manifest, fit report and fit evidence of the pack's curves
                          (tools/fit_loss.py --manifest ... --evidence fit_evidence.json)
  tests/                  every scenario through `mcpowersimpy verify --strict`
  .github/workflows/      CI (below)
  README.md, CHANGELOG.md, license and access terms of the data
```

## Version pin

The pack pins the public package to the release line it was verified with, in the form
`mcpowersimpy >=1.0,<1.1`. Before the pin is raised for a new public release, the pack's KPI
snapshot is captured on the new release (`mcpowersimpy snapshot capture @<case>/scenarios --out
NEW.json`) and compared with the one of the previous release (`mcpowersimpy snapshot compare
OLD.json NEW.json`); every changed KPI is explained by its cause, as in the public repository.

## Data root

Scenario files address the pack's files as `"@<case>/<path>"` (quoted: YAML reserves `@` at the
start of a plain value); the root comes from the entry point (`core.resources.data_root`, group
`mcpowersimpy.data_roots`), so the files resolve wherever the pack is installed. The public package
has two built-in roots: `@mcpowersimpy/` (its `share/` folder: `examples/`, `templates/`,
`data/generic/`, `verification/`) and `@generic/` (the generic data). The commands `run`, `sweep`,
`trace`, `verify --scenario`, `reports` and `snapshot` accept `@<root>/<path>` arguments.

## Scenarios that extend the public examples

A pack scenario is an overlay of a public example (for example a GFM or GFL sequence) with the
units, windows and timers of a specific project:
`extends: "@mcpowersimpy/examples/sst_sequences/sst_gfm_sequence.yaml"`. A mapping that changes
its `type` replaces the base mapping (for example an efficiency model of another kind), and the
canonical unit order makes the results independent of the order in which an overlay appends or
redefines units, so intermediate base files that only remove and re-add units are not needed. The
packaged examples name their data with `@generic/...`, so their data resolve from the pack's
folder as well. Deleting keys of mappings without a `type` in an overlay is planned for v1.1.

## Verification, tests and CI

- Every scenario passes `mcpowersimpy verify --strict`, with the pack's fit evidence
  (`--fit-evidence calibration/fit_evidence.json`) in addition to the generic evidence; declared
  outcomes (intended trips, alarms, timeouts, shortfalls) are in the scenarios' `verification`
  blocks, not in side files.
- Optional: a time-step study of the pack's scenarios,
  `python tools/dt_study.py --root @<case>/scenarios --json FILE --md FILE` (in a checkout of the
  public repository), passed to verify with `--dt-study FILE`.
- CI: install the pinned public release and the pack (not editable), run the tests and
  `mcpowersimpy reports @<case>/scenarios` (run records, verdicts and reports as artifacts), and
  compare the pack's KPI snapshot with the one of the previous public release.

## Interface of the public package

1. Generic data, the provided examples and templates and the verification records as package data
   in the wheel (`mcpowersimpy/share/`), addressed through the data roots `@mcpowersimpy/` and
   `@generic/`.
2. Root-qualified `extends` (`@mcpowersimpy/...`, `@<case>/...`).
3. `mcpowersimpy.verification` and `mcpowersimpy verify` with the fit-evidence schema (schema 1,
   `docs/modules/verification.md`).
4. `mcpowersimpy reports` and `mcpowersimpy snapshot` on any scenario root
   (`mcpowersimpy.reporting.batch`, `mcpowersimpy.reporting.snapshot`); `tools/dt_study.py --root`.
5. The EEMS API 1.0 for plugins and the plugin entry-point groups as documented
   (`docs/modules/eems_api.md`).
