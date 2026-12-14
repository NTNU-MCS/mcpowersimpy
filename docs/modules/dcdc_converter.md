# Non-isolated DC/DC converter and DC hub

Module: `mcpowersimpy.plant.converters.dcdc_converter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

Merges the reference-model types `DCLinkConverter` (forward only) and `BidirDCLinkConverter`. As the D4.2
DC hub section, the battery side is `dc_in` and the LVDC bus `dc_out`; battery discharge
(D4.2 i_b >= 0) is forward flow.

| Port | Kind | Role |
|---|---|---|
| `dc_in` | DC | input in forward flow (battery side of a DC hub) |
| `dc_out` | DC | output in forward flow; regulated port |

Modes (D4.2 name): `P` (CP, default), `I` (CC), `Vdc` (CV on the LV bus, regulates dc_out),
`standby`. Follower references apply at the control port (`control_port`, default `dc_out`;
`dc_in` for a DC hub). Battery-side CV (D4.2, under BMS supervision) is the terminal-voltage
window of the battery (`battery_pack.md`, WP2 commit b).

## Equations

Losses at the axis port A (`efficiency_axis.port`, default `dc_out`; `quantity` power or
current), see `loss_models.md`:

    efficiency curve:  P_B = -eta(x) P_A  (P_A >= 0),   P_B = -P_A / eta(x)  (P_A < 0)
    loss model:        P_B = -P_A + P_loss(x)

D4.2 DC hub: `quadratic_loss_current` at `dc_in`, current:

    p_loss = c0 + c1 |i_b| + c2 i_b^2
    discharge (i_b >= 0):  p_in = v_b i_b,  p_out = p_in - p_loss,  i_lv = p_out / v_lv
    charge (i_b < 0):      p_out = v_b |i_b|,  p_in = p_out + p_loss,  i_lv = -p_in / v_lv
    eta_hub = p_out / (p_out + p_loss)

Mode `I`: current reference at the control port (positive from the bus into the unit, so a
battery discharge is positive as D4.2 i_b). Initial value `i_set_a`; the timeline event
`current_reference` and the supervisor command `set_current` change it
(`scenario_schema.md`, `supervisors.md`). Mode `P` at the battery side gives
i_b* = p_b* / v_b. Current-loop dynamics (D4.2 di_b/dt = alpha (u - i_b)) as an exact
first-order lag with `tau_i_s` = 1 / alpha on the current reference in `P` and `I` (default 0).

## Limits

    -p_max_pu S_out <= P_dc_out <= p_reverse_max_pu S_out                (static, at dc_out)
    max(-i_max, I_prev - rho_i dt) <= I_c <= min(i_max, I_prev + rho_i dt)  (control port c)

The window at one port is mapped to the other through the loss model, so a balancing unit (at
dc_out) and a follower (at the control port) see the same limits. With
`interlock_voltage_window` the window collapses to zero while the control-port voltage is outside
[v_min_pu, v_max_pu]. Flags: `flag_i_limit`, `flag_v_window_limit`. SoC limits are applied by
the battery.

## Parameters

`efficiency` (default constant 0.98), `efficiency_axis` (`port`, `quantity`), `p_max_pu` (1.0),
`p_reverse_max_pu` (default `p_max_pu`; 0 for a forward-only link),
`control_port` (`dc_out`), `i_set_a`, `i_max_a`, `di_max_a_per_s`, `tau_i_s` (0), `v_min_pu`,
`v_max_pu`, `interlock_voltage_window` (false), `i_init_a`. Defaults reproduce the reference model.

## Notation and equation differences

- D4.2 states the hub efficiency curve against the battery-side current; the reference-model code evaluated
  it at the LVDC side. The axis is now selectable; generic scenarios keep the reference-model axis until
  the generic packs are revised (WP7).
- D4.2 lists an LV bus capacitor equation; it is planned for v1.1 with the DC-link dynamics.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loss_models.py` (D4.2 discharge and charge cases, CC mode, slew, window mapping, current limit, lag), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.3.1 (DC hub and non-isolated LVDC converter).
