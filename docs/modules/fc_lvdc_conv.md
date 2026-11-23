# Fuel-cell interface converter

Module: `mcpowersimpy.plant.converters.fc_lvdc_conv`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

Isolated DC/DC converter between the fuel-cell bus and LVDC.

| Port | Kind | Role |
|---|---|---|
| `dc_in` | DC | fuel-cell side |
| `dc_out` | DC | LVDC side; reference and regulated port |

Modes (v0.1 name): `P` (CP), `I` (CC), `Vdc` (CV), `standby`.

## Equations

Two-port and efficiency axis as `dcdc_converter.md` (default: power at dc_out, the v0.1 model).

    -p_max_pu S_out <= P_dc_out <= -p_min_pu S_out
    I mode: P_dc_out = -V_out i_cmd,  i_cmd = clip(clip(i_set_a, i_prev +- i_ramp dt), +-i_max_a)
    Vdc mode: setpoint clip(v_ref_pu, v_min_pu, v_max_pu)

The full CC/CV/CP behaviour with battery-style limits of D4.2 is planned for WP3.

## Parameters

`efficiency`, `efficiency_axis`, `p_min_pu` (-1), `p_max_pu` (1), `v_min_pu`, `v_max_pu`,
`i_max_a`, `i_ramp_a_per_s`, `i_set_a`. The v0.1 `v_set_pu` (CV) is the unit field `v_ref_pu`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.3.2 (galvanically isolated LVDC converter, fuel-cell interface).
