# Regression references

| File | Status | Content |
|---|---|---|
| `sst_vessel_v0_1.json` | behaviour snapshot, checked by `test_sst_vessel.py` | KPIs of the generic SST vessel cases C1 to C3 (fuel, CO2, genset energy and peak, load energy, battery energies, SoC), 0.1 % tolerance |
| `dewatra_paper_v0_1.json` | archive record, not part of the test suite | KPIs of the DeWaTra 2026 paper cases C1 to C3 from the exact paper inputs (local case pack) |

The snapshot was captured with the v0.1 engine from the v0.1 scenario files (`v0_1_sha256` in
the metadata). The v1 engine reproduces it on the schema v1 migration of those files (`sha256`).
It is re-captured with `capture_reference.py` and a CHANGELOG entry whenever a deliberate physics
change shifts its KPIs, or when its scenarios change.

The archive record documents the published results. They remain reproducible from the tag
`v0.1-dewatra` with the v0.1 engine and the paper inputs. The v1 engine reproduced them within
0.1 % when WP1 was completed (November 2026).

Reference: S. Sakhrieh and R. Skjetne, "Modular Scenario-Driven Simulator for Hybrid-Electric
Ship Power Systems", DeWaTra 2026.
