# Non-isolated DC/DC converter

Module: `mcpowersimpy.plant.converters.dcdc_converter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

Merges the v0.1 types `DCLinkConverter` (forward only) and `BidirDCLinkConverter`.

| Port | Kind | Role |
|---|---|---|
| `dc_in` | DC | input in forward flow |
| `dc_out` | DC | output in forward flow; reference and regulated port |

Modes: `P` (default), `Vdc` (regulates dc_out), `standby`.

## Equations

The efficiency curve eta(x) is evaluated at the axis port A (`efficiency_axis.port`, default
`dc_out`), with x the power (default) or the current at A (`efficiency_axis.quantity`). For the
other port B:

    P_B = -eta(x) * P_A   if P_A >= 0   (power enters at A)
    P_B = -P_A / eta(x)   if P_A <  0   (power leaves at A)
    P_loss = P_dc_in + P_dc_out >= 0

With the default axis this is the v0.1 model: P_in = P_out / eta(P_out) forward and
P_in = eta(P_out) * P_out in reverse. Given P_B, P_A follows from a bracketed root search.

The axis quantity must match the curve: `current_csv_si` needs `current`; `pwl_1d`,
`pwl_csv_1d`, `power_csv_si` and `quadratic_loss` need `power`; `constant` takes either. The
current at a DC port is I = |P| / V with V the bus voltage of Section "Bus voltage at L1" in
`unit_contract.md`.

## Limits

    -p_max_pu * S_out <= P_dc_out <= p_reverse_max_pu * S_out

`p_reverse_max_pu` defaults to `p_max_pu`; the migration sets 0 for v0.1 `DCLinkConverter`.

## Parameters

`efficiency` (see below, default constant 0.98), `efficiency_axis` (`port`, `quantity`),
`p_max_pu` (1.0), `p_reverse_max_pu`.

Efficiency curves (`plant/efficiency_config.py`): `constant` (eta), `pwl_1d` (points in pu of
the axis bus), `pwl_csv_1d` (file, x_col, eta_col), `power_csv_si` (file, power_col, eta_col,
power_scale_to_w, extrapolation flags), `current_csv_si` (file, current_col, eta_col,
extrapolation flags), `quadratic_loss` (a0_w, a1, a2_per_w). Values above 1 in CSV files are
read as percent.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.3.1 (DC hub and non-isolated LVDC converter).
