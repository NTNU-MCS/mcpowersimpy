# Regression references

| File | Status | Content |
|---|---|---|
| `sst_vessel.json` | behavior snapshot, checked by `test_sst_vessel.py` | KPIs of the provided SST vessel examples `sst_vessel` and `sst_vessel_eems` (`scenarios/examples/sst_vessel/`; fuel, CO2, genset energy and peak, load energy, battery energies, SoC), 0.1 % tolerance |

The snapshot was captured from the provided examples (v1 models with public data; SHA-256 of each
file in the metadata). It is re-captured with `capture_reference.py` and a CHANGELOG entry
whenever a deliberate physics change shifts its KPIs, or when its scenarios change.
