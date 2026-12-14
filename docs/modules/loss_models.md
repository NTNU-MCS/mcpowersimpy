# Converter loss and efficiency models

Modules: `mcpowersimpy.core.efficiency` (models, fit), `mcpowersimpy.plant.efficiency_config`
(strict specs), `mcpowersimpy.plant.common` (two-port, lag, overload). Used by
`AFEMvacMvdcConverter`, `DABMvdcLvdcConverter`, `LvdcLvacInverter`, `DcDcConverter` and
`FcLvdcConv`.

## Two-port

A converter has an input port and an output port (forward flow input to output). Its loss model
is evaluated at the axis port A (`efficiency_axis.port`, `efficiency_axis.quantity` = power or
current); B is the other port. Port powers are positive from the bus into the unit.

Efficiency curves eta(x):

    P_B = -eta(x) P_A        if P_A >= 0  (power enters at A)
    P_B = -P_A / eta(x)      if P_A <  0  (power leaves at A)

Loss models P_loss(x) (D4.2 quadratic loss fits):

    P_B = -P_A + P_loss(x)   in both directions,   P_loss(0) = a0 (standby loss)

In both cases P_loss = P_A + P_B >= 0. Given P_B, P_A follows from a bracketed root search;
P_A - P_loss(P_A) is increasing for every physical loss model (dP_loss/dP < 1). The standby loss
a0 is drawn while the unit is in RUN at zero transfer, from the port whose power is not
prescribed (decision D5 of the WP2 plan). x = |P_A| or |I_A|, with I = |P| / V on DC ports and
I = |P| / (sqrt(3) V_LL) on AC ports at the bus voltage.

| type | axis | model |
|---|---|---|
| `constant` | none | eta |
| `pwl_1d`, `pwl_csv_1d` | load in pu of `rating_w` (default: axis bus S_base) | eta, linear interpolation, end values held |
| `power_csv_si` | power (W) | eta, optional linear extrapolation |
| `current_csv_si` | current (A) | eta, optional linear extrapolation |
| `table_2d` | power (W) and voltage of `voltage_port` (V) | eta, bilinear, end values held |
| `quadratic_loss` | power (W) | P_loss = a0_w + a1 abs(P) + a2_per_w P^2 |
| `quadratic_loss_pu` | power in pu of `rating_w` (default: axis bus S_base) | P_loss = S_r (a0_pu + a1 abs(p) + a2_pu p^2), p = P / S_r |
| `quadratic_loss_current` | current (A) | P_loss = a0_w + a1_w_per_a abs(I) + a2_w_per_a2 I^2 |
| `directional` | as its parts | `forward` spec for input to output flow, `reverse` otherwise |

CSV efficiencies above 1 are read as percent. `table_2d` reads a long-format CSV (one row per
grid point) and requires a complete grid.

## Curve rating (WP7)

A per-unit curve refers to the S_base of the axis bus unless it carries `rating_w`, its own
per-unit base in W: x = abs(P_A) / `rating_w`. A curve published on a rated power (for example the
Ghimire et al. (2022) tables, sampled from 0.05 to 1.0 pu, and the Chen et al. (2023) DAB curves
on the 200 kW prototype) is applied to a converter of another size with `rating_w` equal to that
converter's rating, independent of the bus base. The end hold of the `pwl` curves acts on the
rescaled axis, so a Ghimire curve keeps its 5 % value below 5 % of `rating_w` (the lower validity
limit of the source). `quadratic_loss_pu` is the per-unit form of `quadratic_loss` (equal to it
with a0_w = a0_pu S_r and a2_per_w = a2_pu / S_r), for fits such as
`share/data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv`; its a0 is a standby loss, an
addition of this repository to sources that assume zero no-load loss. The 5 % lower validity
limit of the Ghimire data therefore has two forms: a hold for the `pwl` curves (eta held at its
5 % value) and, for the quadratic fits (`quadratic_loss`, `quadratic_loss_pu`, the genset
`generator_loss`), no hold: below 5 % of the rating the fit is an extrapolation (documented, not
clamped), because a hold would contradict the standby loss a0. The standby loss a0 is drawn only
in lifecycle state RUN in an active mode; it is zero in mode `standby` or `off` and outside RUN
(`OFF`, `READY`, `FAULT`). No converter with a loss model has the `passive` mode (only
`AcTransformer`, whose core loss is its own model). In a drive chain the
rating is the stage `rating_w` (or the load's `drive_rating_w`); a curve-level `rating_w` is
rejected there. Without `rating_w` the results are unchanged from before WP7.

## D4.2 loss fits mapped to the axis

| Unit | D4.2 | Axis |
|---|---|---|
| AFE | p_loss = a0 + a1 abs(p_mvac) + a2 p_mvac^2, eta = 1 - p_loss / abs(p_mvac) | `ac`, power |
| DAB | p_loss = b0 + b1 abs(p_dab) + b2 p_dab^2, eta = p_dab / (p_dab + p_loss) | `lv`, power |
| DC hub | p_loss = c0 + c1 abs(i_b) + c2 i_b^2, eta = p_out / (p_out + p_loss) | battery port, current |
| FC converter (option A) | p_loss = d0 + d1 abs(p_out) + d2 p_out^2 | `dc_out`, power |
| Inverter | p_loss = f_inv(p_lvac, V_lvdc) | `ac`, `table_2d` with `voltage_port: dc` |

## Fit

`fit_quadratic_loss(x, eta, quantity, reference, voltage_v)` fits a0, a1, a2 >= 0 to efficiency
points. `reference` states whether the power of a point is the output power
(eta = P / (P + P_loss)) or the input power (eta = 1 - P_loss / P). The fit minimises the
weighted loss residual with weights d eta / d P_loss (eta^2 / P or 1 / P), so the residuals are
first-order efficiency errors. Non-negativity (loss >= 0 and increasing with load) is solved
exactly by enumerating the active sets of the three coefficients. The result reports the exact
absolute efficiency error at every point against the D4.2 target of +-0.3 % absolute
(`ETA_FIT_TOL`, deviation No. 4). Where a quadratic does not meet the target, the table model is
used.

## Dynamics and limits helpers

- `first_order_lag(x, x_ref, tau, dt)`: x[k+1] = x_ref + (x[k] - x_ref) exp(-dt / tau), the exact
  discretisation of a closed-loop first-order lag with the reference held over the step
  (deviation No. 2). Used for the AFE and inverter P loops, the DAB phase shift and the DC hub
  current loop in follower modes. tau = 0 (default) or a ramp-free step gives the reference.
- `OverloadBudget(factor, t_on_s, t_period_s)`: up to `factor` times rating while the overload
  time budget b > 0. b decreases by dt above rating and recovers at t_on / (t_period - t_on) per
  second at or below rating, so a full budget used at once is restored after t_period - t_on.
  An exhausted budget locks the overload until b = t_on again; otherwise each recovery step would
  re-enable a short overload and the unit would alternate between factor and rating.

## Notation and equation differences

- D4.2 uses an output-referred efficiency for the DAB and the DC hub
  (eta = p_out / (p_out + p_loss)) and an input-referred one for the AFE and the FC converter
  (eta = 1 - p_loss / abs(p_in)). Both follow from the axis choice above; the fit takes the
  reference explicitly.
- D4.2 Sec. 4.2.2 names the DAB efficiency eta_afe after its loss equation; it is eta_dab.
- D4.2 Sec. 4.2.2 writes i_lv = eta_dab p_dab / v_lv together with i_mv = (p_dab + p_loss) /
  v_mv; this counts the loss twice. The implementation uses p_lv = p_dab (deviation in
  `docs/d42_deviations.md`).
- The HES background note (`HESmdl`, shoreside charging) writes the BESS converter efficiency as
  eta_dcdc+ (discharging) and eta_dcdc- (charging). These map to the `directional` spec
  (forward and reverse).

## Tests

`tests/unit/test_loss_models.py`: forward, reverse and standby hand calculations; D4.2 DC hub
discharge and charge cases; directional AFE Q1/Q3; AFE loss referred to the AC side; bilinear
2-D table; fit recovery, current axis, non-negativity and error report; lag and overload
sequences; contract properties (loss >= 0, finite, round trip) over the new configurations.
`tests/unit/test_efficiency_rating.py`: `rating_w` axis, unchanged default, 5 % hold under
rescaling, `quadratic_loss_pu` equal to the hand-converted SI form (standby loss included), the
axis bus default in a converter, rating override, rejection in drive chains.

## References

- D4.2 Sec. 4.2.1 to 4.3.2 (loss fits) and Ch. 8 (+-0.3 % absolute efficiency target).
- `docs/d42_deviations.md`, Nos. 2 and 4.
