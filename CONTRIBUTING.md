# Contributing to mcpowersimpy

Contributions (bug reports, model improvements, data with a citable source, new examples) are
welcome through issues and pull requests.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]" -c constraints/py3.12.txt   # py3.10.txt on Python 3.10
```

The constraints files list the library versions that CI tests with.

## Before a pull request

- `ruff check .` and `ruff format --check .` pass.
- `pytest -q -m "not slow"` passes (fast tiers); `pytest -q` also runs the slow tier (6 h missions
  and regressions, a few minutes in total).
- KPIs: every change that moves a KPI is explained by its cause. Capture a snapshot on the base
  commit and on your change and compare them (`python tools/kpi_snapshot.py capture`, then
  `python tools/kpi_snapshot.py compare OLD NEW --rel 0`); list every changed, removed and new key
  in the pull request. A deliberate change of the regression reference
  (`tests/regression/reference/`) needs a CHANGELOG entry.
- Examples and templates stay verified (`mcpowersimpy reports`); a change to a curated example
  also regenerates the time-step study (`python tools/dt_study.py`).

## New unit models

Every new unit type ships with:

- its equations in the class docstring and in `docs/modules/<unit>.md`, with references;
- the port sign convention (positive from the bus into the unit) and the loss closure
  (sum of port powers + internal source power >= 0);
- unit tests for sign, loss non-negativity, limits, NaN/Inf and an equation check against a hand
  calculation (`tests/unit`), and the shared contract suite (`tests/unit/test_contract_suite.py`).

Core code contains no case-specific bus names, unit names or parameter values; case data belong
in scenarios and case packs.

## Data

Files in `src/mcpowersimpy/share/data/generic/` come from public sources with the numeric values
cited, or are synthetic and labelled as such; each has an entry in its `SOURCES.md` (source,
licence, date, processing). Project or partner data never enter this repository: they belong in a
separate case pack (`docs/case_packs.md`). Synthetic data used only by tests go to
`tests/fixtures/data/`.

## Writing style for docs

Concise, formal and declarative; future work in hedged wording ("is planned to").

## Licence

By contributing you agree that your contribution is licensed under GPL-3.0-or-later, the licence
of the project.
