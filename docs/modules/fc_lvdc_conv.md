# Fuel-cell interface converter

Module: `mcpowersimpy.plant.converters.fc_lvdc_conv`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

Isolated DC/DC converter between the fuel-cell stack and LVDC (D4.2 option A, converter-only
map). Option B, the fuel cell and converter as one unit with a combined map, is
`FuelCellSystem` (`fuel_cell_system.md`).

| Port | Kind | Role |
|---|---|---|
| `dc_in` | DC | fuel-cell stack side |
| `dc_out` | DC | LVDC side; reference and regulated port |

| Mode | D4.2 | Behaviour |
|---|---|---|
| `P` (default) | CP | power reference at dc_out |
| `I` | CC | LVDC current reference i_lvdc* (positive into LVDC) |
| `Vdc` | CV | regulates dc_out at clip(v_ref_pu, v_min_pu, v_max_pu) |
| `standby` | | no power |

Chain roles in option A (deviation No. 14): the stack is a `FuelCell` in `Vdc` on dc_in (it
balances the stack bus and publishes the stack voltage), and the EMS request goes to this
converter in `P` or `I`. CV regulates LVDC ideally at L1; the D4.2 PI voltage loop is planned for
the L2 fidelity level in v1.1 (deviation No. 2).

## Equations

Two-port and efficiency axis as `dcdc_converter.md` (default: power at dc_out, as in the reference model).
D4.2 converter-only map, `quadratic_loss` at dc_out:

    p_loss = d0 + d1 |p_out| + d2 p_out^2,  p_in = p_out + p_loss,  eta_dcfc = p_out / p_in

With i = -P_dc_out / V_out (current injected into the LVDC bus, D4.2 i_lvdc):

    -p_max_pu S_out <= P_dc_out <= -p_min_pu S_out                         (static)
    max(-i_max, i_prev - rho_I dt) <= i <= min(i_max, i_prev + rho_I dt)   (LV current, ramp)
    |P_dc_out - P_prev| <= rho_P S_out dt                                   (power ramp)
    P_dc_in <= V_fc i_fc,max                                                (stack current)
    P_dc_in >= p_in_min_w                                                   (minimum stack draw)
    I mode: P_dc_out = -V_out i_cmd,  i_cmd = clip(clip(i_ref, i_prev +- rho_I dt), +-i_max_a)
    Vdc mode: setpoint clip(v_ref_pu, v_min_pu, v_max_pu)

i_ref is the CC reference i_lvdc* (A, positive into LVDC as D4.2): initial value `i_set_a`, then
the timeline event `current_reference` or the supervisor command `set_current` (C1).

The stack-side limits are mapped to dc_out through the loss model. V_fc is the voltage of the
stack bus; a `FuelCell` in `Vdc` publishes v_fc(i_prev) there, so the stack-current limit, the
stack-side current `I_in_A` and the voltage interlock use the stack voltage (C4). The converter's
stack-side current P_dc_in / V_fc is the net stack current i_net = i - i_bop of the fuel cell
(deviation No. 13). With `interlock_voltage_windows` the window collapses to zero while the stack
voltage is outside [v_fc_min_pu, v_fc_max_pu] or the LV voltage outside [v_min_pu, v_max_pu].

Minimum stack draw (`p_in_min_w`, default 0): the minimum load of the stack, for example
P_net(i_min) or p_min_pu P_rated of the `FuelCell`. A reference below it delivers the equivalent
of the minimum at dc_out (`flag_p_min_limit`); the balancing set of the LVDC bus absorbs the
surplus. The fuel cell balances its stack bus within its own window, so without this parameter a
reference below the stack minimum has no feasible balance on the stack bus. The minimum draw is
applied to the static window before the current and power ramps. Where a ramp or current limit
does not overlap it, the least delivery that meets the minimum is held, so the ramps yield: on
the first step from zero, the converter steps to the minimum and ramps from there
(`tests/integration/test_fc_chain.py`).

Direction (C6): the converter is bidirectional (`p_min_pu` default -1). A fuel cell cannot absorb
power. Since WP4 the transfer clip of the network balance (`network_balance.md`) reduces a
reverse request that would feed a stack bus that nobody absorbs, so no power flows into the
stack; the converter then draws only its own loss from LVDC, and the rest of the request is
booked as clipped power (`P_clipped_W`). Option-A scenarios keep `p_min_pu: 0`, which closes the
reverse window in the converter itself (the WP3 build warning for `p_min_pu < 0` was removed).

Start-up (WP4): the minimum draw is armed once the stack-side draw has reached `p_in_min_w`
in RUN. After a start through the lifecycle (OFF, PRECHARGE, READY, RUN) it ramps in: where the
minimum and the ramps do not overlap, the ramps take precedence until the minimum is reached;
after that the minimum takes precedence. A converter configured to start in RUN starts armed
(WP3 behaviour, unchanged); leaving RUN or mode `standby` disarms it. Example: with
`ramp_p_pu_per_s` 0.08 on 100 kVA the converter delivers 8 kW in its first RUN step and the least
delivery that meets 10 kW at the stack in the second (`tests/integration/test_fc_chain.py`).

Network build warnings (`Unit.network_warnings`): `p_in_min_w` below the minimum load of a
`FuelCell` in `Vdc` on dc_in; converter power ramp at dc_out above the power ramp of that fuel
cell (the stack-side change is larger by the converter loss; WP3 carry-over).

Flags: `flag_i_limit` (LV or stack current), `flag_v_window_limit`, `flag_p_min_limit` (at or
below the minimum draw in RUN).

## Parameters

`efficiency`, `efficiency_axis`, `p_min_pu` (-1), `p_max_pu` (1), `v_min_pu`, `v_max_pu`,
`v_fc_min_pu`, `v_fc_max_pu`, `interlock_voltage_windows` (false), `i_max_a`, `i_ramp_a_per_s`,
`i_fc_max_a`, `ramp_p_pu_per_s`, `p_in_min_w` (0), `i_set_a`. The reference-model `v_set_pu` (CV) is the
unit field `v_ref_pu`. Defaults reproduce the reference model.

Converter curve of record for generic option-A data: the boost DC/DC model of Ghimire et al.
(2022, Table VIII, quadratic loss fit; `share/data/generic/SOURCES.md`). Reddy et al. (2024) also model
the fuel-cell converter as a unidirectional boost.

## Notation and equation differences

- D4.2 defines the converter-only efficiency as eta_dcfc = 1 - p_loss / |p_in| with the loss fitted
  against p_out; both are consistent with p_in = p_out + p_loss.
- D4.2 lists i_fc as both "FC stack current (positive when the converter draws from the stack)"
  and "FC net output current". The fuel cell resolves the gross, net and BoP currents
  (deviation No. 13); the converter sees the net current.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and
parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits),
`tests/unit/test_loss_models.py` (option A loss, LV and stack current limits),
`tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values
in `tests/unit/reference/plant_golden.json`), `tests/integration/test_fc_chain.py` (option A
against option B, minimum load with the BESS absorbing the surplus, stack-current limit at the
published stack voltage, no power into the stack, build warnings),
`tests/integration/test_current_reference.py` (CC reference by timeline).

## References

- D4.2 Sec. 4.3.2 (galvanically isolated LVDC converter, fuel-cell interface).
- Ghimire P. et al. (2022), Table VIII (boost DC/DC loss model); Reddy et al. (2024).
