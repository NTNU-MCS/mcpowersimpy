# Verification (D4.2 Ch. 8 "verified" list)

Modules: `mcpowersimpy.verification` (`checks`, `verdict`, `evidence`, `folder`), command
`mcpowersimpy verify` (`docs/modules/cli.md`). WP7 (checks in the tests), WP8 (package module,
verdicts, fit evidence, dt study, command and CI recipe).

D4.2 Ch. 8 lists what must hold for a scenario to be marked "verified": sequences, conservation,
limits, loss maps, numerics and, with an EEMS, the KPI targets. `mcpowersimpy verify RUN_DIR`
forms one verdict per item from the run folder and the evidence files, writes `verify.json` and
`verify.md`, and `mcpowersimpy report` adds the verdict table to `kpi_report.md`. A run is
verified when no item is FAIL.

## Verification and validation

Version 1.0 implements the D4.2 Ch. 8 verification: the "verified" list, items 1 to 6, as
described on this page. D4.2 Ch. 8 also defines validation, the comparison of the simulator
outputs with measurements, progressing from component validation to subsystem validation and
system validation, with targets that include an SoC tracking error of at most 1 % absolute and a
hydrogen use within 3 % relative to the measurements over a profile. Validation needs measured
data from the Energy House tests; it is planned after those tests, and its results are planned
to be reported with a later release. A verified run therefore states that the results are
consistent with the model equations, the data and the limits; it does not state that the model
reproduces a measured system.

## Verdicts

| Verdict | Meaning |
|---|---|
| PASS | the item holds |
| FAIL | the item does not hold (reasons listed) |
| PASS (flagged) | the item holds with a stated limitation (proxies, per-unit curves scaled to the unit rating, time-step sensitivity not assessed) |
| N/A | not applicable, with the reason |

## Items

| Item | Checks (module `checks`; tolerances) |
|---|---|
| 1 Sequences | PMS alarms and timeouts equal to the declared counts; no rejected command, no role rejection |
| 2 Conservation | max per-step bus residual <= 1e-3 pu; every unit loss >= -1e-6 W; no unit flow problem; terminal energy closure <= 1e-8 relative; SoC-basis closure rest <= 1e-8 relative with the quadrature term within its analytical bound (capacity fade and the book's mean-SoH basis reported) |
| 3 Limits | battery SoC inside its window; DC links within `kpi.dc_link_tol_pu` while live; unserved and curtailed energy zero, or equal to the declared values within `rel_tol` |
| 4 Loss maps | stage efficiency in (0, 1] at every step with through power; each loss-model source of a unit classified against the fit evidence (below) |
| 5 Numerics | every channel finite, solver converged at every step; time-step sensitivity from the dt-study record of the scenario (matched by fingerprint) |
| 6 KPI targets | N/A without an EEMS; with a rule-based EEMS (`GensetPeakShaving`, `SocChargePlan`) N/A: the D4.2 targets (10 to 20 % energy-efficiency gain, 5 to 10 % lifetime improvement) are assessed with optimised strategies in T4.4, evidence `docs/verification/generic_eems.md`; with another strategy N/A: assess by paired runs (`compare`) |

The equations of the energy closures are in the docstring of `verification/checks.py`
(terminal basis and SoC basis with the quadrature, capacity-fade and book-basis terms).

## Declared outcomes

A scenario with an intended trip, timeout or physical shortfall declares it in its
`verification` block (`config.schema.VerificationSpec`): `expected_alarms`,
`expected_timeouts`, `expected_unserved_kwh`, `expected_curtailed_kwh` (None: must be zero),
`rel_tol`, `note`. Example: `share/examples/scale_up/scale_up_degraded.yaml` declares the
3.4043692 kWh unserved during the BESS ride-through in slow steaming.

## Fit evidence (item 4)

`share/data/generic/efficiency/fit_evidence.json` (`tools/fit_loss.py`; test: equal to a fresh
regeneration) lists per efficiency data file the dataset, source, kind (`published` or
`synthetic`), whether the curve is on its own per-unit base (`per_unit`), the error of the table
model and of the quadratic fit at the supplied points, and the uses in which the curve is a proxy;
per coefficient set (`quadratic_loss_pu`, for example the Ghimire generator loss) the error of
the fit. A unit's sources are its efficiency files (run provenance) and its `quadratic_loss_pu`
coefficients:

| Source | Verdict |
|---|---|
| published data, model within +-0.3 % absolute at the supplied points | PASS (flag `scaled` for a per-unit curve) |
| published data, outside the tolerance | FAIL |
| proxy in this use (diode-rectifier curve as AFE efficiency; Ghimire inverter and motor in a load's drive chain, outside their class) | N/A: proxy, no supplier data (flag `proxy`) |
| synthetic data | N/A: synthetic, no supplier data |
| transformer loss parameters of a standard; constant efficiency, other tables, hand-set coefficients | N/A (reason) |

The scenario verdict of item 4 is FAIL if a source fails or an efficiency leaves (0, 1], PASS
if every unit passes, PASS (flagged) if some units are N/A, N/A if none passes. Project case
packs supply their own evidence file (`--fit-evidence`, repeatable) with the vendor curves and
their fit errors; it adds to the packaged generic evidence, and an entry for the same data file
(same path or SHA-256) or the same coefficient set in two evidence files is an error (no silent
override). The pack's evidence is written by `python tools/fit_loss.py --manifest M.yaml --out R.md --evidence E.json`
(optional annotations `kind`, `per_unit`, `proxy` per manifest entry).

## Time-step sensitivity (item 5)

`tools/dt_study.py` runs every curated example at dt = 0.25, 0.5, 1 and 2 s over a common
horizon and writes `docs/verification/dt_study.md` and `dt_study.json` (method and bounds in the
tool docstring). `verify` looks up the record by the scenario fingerprint (SHA-256 over the LF
SHA-256 of the scenario chain): PASS or FAIL as recorded; a scenario without a current record
(edited after the study, or not a curated example) is PASS (flagged) when it is otherwise
finite and converged. `tests/system/test_examples.py` checks that every curated example has a
current record.

## Continuous integration

`.github/workflows/kpi-reports.yml` (push to `v1-dev`, manual dispatch) runs
`tools/ci_reports.py` (a wrapper of `mcpowersimpy reports`): run, verify and report of every
example and template, the paired
comparisons, a verdict summary, and the run records, verdicts and reports as an artifact; the
dt study on manual dispatch. `docs/verification/examples.md` is the same table written
locally (`--page`).

The CI job `wheel` (`.github/workflows/ci.yml`) builds the wheel and the sdist, checks their
contents (only the package, no project files), installs the wheel (not editable) in a fresh
environment and, outside the checkout, runs `mcpowersimpy reports` on every packaged example and
template and the case-pack template's own test (`examples/case_pack_template/tests`).

## Verification of the module

`tests/unit/test_verification_evidence.py` (classification, coefficient and path matching,
declared outcomes, dt record, tracked evidence current), `tests/system/test_cli_inprocess.py`
(verify and report of windows of the two SST vessel examples, a changed scenario rejected,
profile check),
`tests/system/test_examples.py` (every example and template verified; dt records current),
`tests/system/test_energy_closure.py` (closures over all generic scenarios).

## References

- STEESMAT D4.2, Ch. 8 (outputs, default targets, "verified" list) and Conclusion
  (continuous-integration recipes that regenerate KPI reports).
