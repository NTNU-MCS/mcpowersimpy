# Case packs in a separate repository (design note)

Status: design note (WP8), no implementation; the public-package parts are planned for WP9.

A project case pack (configured simulators of a project: confidential component data, test
plans as configuration, project scenarios) lives in its own private repository and depends on
the public `mcpowersimpy` package. This note proposes its layout, the version pin, the data
root, how its scenarios extend the public examples, its tests and CI, and what the public package
must offer for it.

## Scope and licence

The private repository holds data and scenarios only, plus the minimal registration of its data
root (one entry point). Code stays out of it: plugins, strategies or unit types written against
`mcpowersimpy` (GPL-3.0-or-later) are derived works and become GPL-bound when they are shared
outside the organisation that holds the case pack. Such code belongs in the public package, or in
a separately licensed plugin whose licence is decided before it is shared. Data and scenario
files are not code and keep the terms agreed with the data owners.

## Layout

```
<case>-casepack/
  pyproject.toml          name "mcpowersimpy-<case>"; dependency "mcpowersimpy ~= 1.0";
                          entry point [project.entry-points."mcpowersimpy.data_roots"]
                          <case> = "<pkg>:data_root"
  src/<pkg>/__init__.py   data_root() and scenarios_root() only
  data/                   component data, OCV and efficiency curves, load profiles (as today
                          in the git-ignored project data folder)
  calibration/            fit manifest, local fit report, fit evidence
                          (tools/fit_loss.py --manifest ... --evidence fit_evidence.json)
  scenarios/              project scenarios; declared outcomes in each scenario's
                          `verification` block
  tests/                  every scenario through `mcpowersimpy verify --strict`; KPI snapshot
                          of the pack per public release
  .github/workflows/      private CI (below)
  README.md, CHANGELOG.md, licence and access terms of the data
```

## Version pin

The pack pins the public package with a compatible-release specifier (`~= 1.0`) and its CI runs
on the pinned release tag and on the public integration branch. Each public release gets a KPI
snapshot of the pack (`tools/kpi_snapshot.py`); changed KPIs are reported by cause as in the
public repository before the pin is raised.

## Data root

Scenario files address the pack's data as `@<case>/<path>`; the root comes from the entry point
(`core.resources.data_root`, group `mcpowersimpy.data_roots`), so the files resolve wherever the
pack is installed. The public generic data are addressed in the same way once they are packaged
(WP9: `@generic/...`).

## Scenarios that extend the public examples

A pack scenario is an overlay of a public example (for example a GFM or GFL sequence) with the
project's units, windows and timers. Two features already serve this: a mapping that changes its
`type` replaces the base mapping (for example an efficiency model of another kind), and the
canonical unit order makes the results independent of the order in which an overlay appends or
redefines units. Intermediate base files that only remove and re-add units are therefore no
longer needed; a direct overlay gives the same results. Missing for packs outside the public
checkout (WP9): an `extends` that names a package root, for example
`extends: "@mcpowersimpy/examples/sst_sequences/sst_gfm_sequence.yaml"`, and an overlay option to
delete keys of mappings without a `type`.

## Verification, tests and CI

- Every scenario passes `mcpowersimpy verify --strict` with the pack's fit evidence
  (`--fit-evidence calibration/fit_evidence.json`) in addition to the generic evidence; declared
  outcomes (intended trips, alarms, timeouts, shortfalls) are in the scenarios' `verification`
  blocks, not in side files.
- Optional: a time-step study of the pack's scenarios with `tools/dt_study.py` (item 5 of the
  verdicts) once the tool can take a scenario root.
- Private CI: install the pinned public release, run `verify --strict` and the reports of every
  scenario, keep the run records, verdicts and reports as artifacts, and compare the KPI snapshot
  with the one of the previous public release.

## What the public package must offer (WP9)

1. Generic data and the curated examples as package data in the wheel, addressed through data
   roots (package review S1).
2. Root-qualified `extends` (`@mcpowersimpy/...`) and an overlay option to delete keys.
3. `mcpowersimpy.verification` and `mcpowersimpy verify` as a stable interface (done in WP8),
   with the fit-evidence schema (schema 1) documented as part of it.
4. `kpi_snapshot` and `dt_study` usable on an external scenario root (today tools of the
   checkout).
5. A stable EEMS API version for plugins (1.0) and the plugin entry-point groups as documented.
