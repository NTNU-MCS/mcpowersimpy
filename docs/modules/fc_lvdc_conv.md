# Fuel-cell interface converter

Module: `mcpowersimpy.plant.converters.fc_lvdc_conv`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

Isolated DC/DC converter between the fuel-cell stack and LVDC.

| Port | Kind | Role |
|---|---|---|
| `dc_in` | DC | fuel-cell stack side |
| `dc_out` | DC | LVDC side; reference and regulated port |

Modes (v0.1 name): `P` (CP), `I` (CC), `Vdc` (CV), `standby`.

## Equations

Two-port and efficiency axis as `dcdc_converter.md` (default: power at dc_out, the v0.1 model).
D4.2 converter-only map (option A), `quadratic_loss` at dc_out:

    p_loss = d0 + d1 |p_out| + d2 p_out^2,  p_in = p_out + p_loss,  eta_dcfc = p_out / p_in

With i = -P_dc_out / V_out (current injected into the LVDC bus, D4.2 i_lvdc):

    -p_max_pu S_out <= P_dc_out <= -p_min_pu S_out                         (static)
    max(-i_max, i_prev - rho_I dt) <= i <= min(i_max, i_prev + rho_I dt)   (LV current, ramp)
    |P_dc_out - P_prev| <= rho_P S_out dt                                   (power ramp)
    P_dc_in <= V_fc i_fc,max                                                (stack current)
    I mode: P_dc_out = -V_out i_cmd,  i_cmd = clip(clip(i_ref, i_prev +- rho_I dt), +-i_max_a)
    Vdc mode: setpoint clip(v_ref_pu, v_min_pu, v_max_pu)

i_ref is the CC reference i_lvdc* (A, positive into LVDC as D4.2): initial value `i_set_a`, then
the timeline event `current_reference` or the supervisor command `set_current` (C1).
The stack-current limit is mapped to dc_out through the loss model. With
`interlock_voltage_windows` the window collapses to zero while the stack voltage is outside
[v_fc_min_pu, v_fc_max_pu] or the LV voltage outside [v_min_pu, v_max_pu]. Flags:
`flag_i_limit`, `flag_v_window_limit`.

The full CC/CV/CP behaviour, the combined FC + converter map (option B) and the BoP current
relation i_fc = i_fc,gross + i_BoP of D4.2 are planned for WP3.

## Parameters

`efficiency`, `efficiency_axis`, `p_min_pu` (-1), `p_max_pu` (1), `v_min_pu`, `v_max_pu`,
`v_fc_min_pu`, `v_fc_max_pu`, `interlock_voltage_windows` (false), `i_max_a`, `i_ramp_a_per_s`,
`i_fc_max_a`, `ramp_p_pu_per_s`, `i_set_a`. The v0.1 `v_set_pu` (CV) is the unit field
`v_ref_pu`. Defaults reproduce the v0.1 model.

## Notation and equation differences

- D4.2 defines the converter-only efficiency as eta_dcfc = 1 - p_loss / |p_in| with the loss fitted
  against p_out; both are consistent with p_in = p_out + p_loss.
- D4.2 lists i_fc as both "FC stack current (positive when the converter draws from the stack)"
  and "FC net output current"; WP3 resolves the gross, net and BoP currents.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loss_models.py` (option A loss, LV and stack current limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.3.2 (galvanically isolated LVDC converter, fuel-cell interface).
