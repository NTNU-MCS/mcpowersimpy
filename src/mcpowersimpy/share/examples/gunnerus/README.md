# R/V Gunnerus transit (offline mcsimpy coupling)

`mcsimpy_gunnerus_transit.yaml`: the shaft power trace of an R/V Gunnerus speed mission
(harbour 6 kn, transit 10 kn, 0.5 m/s head current; 2100 s at 1 s), generated offline with the
mcsimpy 3-DOF model and committed as `share/data/generic/load_profiles/mcsimpy_gunnerus_transit.csv`
with its sidecar. One load per propulsor imports its column (`quantity: shaft_power`) through
the drive chain (Ghimire et al. 2022 inverter then motor, 500 kW each, assumed rating) from an
ideal LVDC supply; no hotel load. WP6, D4.2 Sec. 4.7.2 and 6.5; `docs/modules/mcsimpy_bridge.md`.

`gunnerus_transit.mission.yaml` is the bridge spec (not a scenario) that regenerates the trace:

```bash
# needs mcsimpy: pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3
mcpowersimpy trace mcsimpy @mcpowersimpy/examples/gunnerus/gunnerus_transit.mission.yaml \
    --out outputs/traces/gunnerus.csv
mcpowersimpy run @mcpowersimpy/examples/gunnerus/mcsimpy_gunnerus_transit.yaml --out outputs/gunnerus
```

The example was already on the v1 drive models in WP6 and is unchanged in WP7 (KPIs identical at
relative tolerance 0). The bridge parameters are assumed values, not vessel data.
