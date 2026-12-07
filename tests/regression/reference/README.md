# Regression references

| File | Status | Content |
|---|---|---|
| `sst_vessel_v1.json` | behaviour snapshot, checked by `test_sst_vessel.py` | KPIs of the curated SST vessel examples C1 to C3 (`scenarios/examples/sst_vessel/`; fuel, CO2, genset energy and peak, load energy, battery energies, SoC), 0.1 % tolerance |
| `dewatra_paper_v0_1.json` | archive record, not part of the test suite | KPIs of the DeWaTra 2026 paper cases C1 to C3 from the exact paper inputs (local case pack) |

The snapshot was captured from the curated v1 examples (WP7: v1 models with public data; SHA-256
of each file in the metadata). It replaced `sst_vessel_v0_1.json`, the v0.1-engine snapshot of the
v0.1 scenario files, which was deleted in WP7; its values are listed in
`docs/verification/wp7_v0_1_to_v1.md` and remain in git history. The snapshot is re-captured with
`capture_reference.py` and a CHANGELOG entry whenever a deliberate physics change shifts its
KPIs, or when its scenarios change.

The archive record documents the published results. They remain reproducible from the tag
`v0.1-dewatra` with the v0.1 engine and the paper inputs. The v1 engine reproduced them within
0.1 % when WP1 was completed (November 2026).

Reference: S. Sakhrieh and R. Skjetne, "Modular Scenario-Driven Simulator for Hybrid-Electric
Ship Power Systems", DeWaTra 2026.
