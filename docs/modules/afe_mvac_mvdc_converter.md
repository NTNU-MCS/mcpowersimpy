# Active front-end converter

Module: `mcpowersimpy.plant.converters.afe_mvac_mvdc_converter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind | Role |
|---|---|---|
| `ac` | AC | input in rectifier (Q1) flow |
| `dc` | DC | output in rectifier flow; reference and regulated port |

Modes: `P` (default), `Vdc` (regulates the DC bus; grid-following, GFL), `Vf` and `droop`
(grid-forming, GFM: regulate the AC bus; WP4), `standby`. Inverter flow (Q3, dc to ac) is allowed
when `p_min_pu < 0`.

## Grid-forming at L1 (D4.2 Sec. 4.2.1; deviation No. 15)

In `Vf` the AFE forms its AC bus at (v_ref, f_ref) and delivers the island balance
D_ac = -P_ac at port `ac` (the regulated port in these modes). In `droop` it shares the island
with other droop units, for example gensets or a second grid-forming unit, by the law

    D_ac = p0 + k delta,   delta = (f_ref - f) / f_ref

D4.2 specifies the P-omega droop omega* = omega_0 + k_omega (p* - p). With omega_0 = 1 pu this
gives p0 = p* S_ac and k = S_ac / k_omega (W per pu); the scenario gives `droop: {k_w, p0_w}`.
The window of D at `dc` (static, ramp, AC current, overload and Q3 limits, as in GFL) is mapped
through the loss model to `ac`. Delivering power into the AC bus is reverse flow (Q3) and needs
`p_min_pu < 0`. Reactive power at `ac` is the AFE's share of the island's Q (bookkeeping at L1);
the AC current limit uses the Q of the previous step, and `q_cmd_pu` reports it.

Not modelled at L1: voltage synthesis, the virtual impedance (r_v, x_v), the voltage loop and the
internal oscillator (L2, v1.1), consistent with D4.2 Sec. 3.1 (functional level) and deviation
No. 3. Generic example: `tests/integration/test_gfm_chain.py` (AFE in `Vf` forms MVAC, the DAB
holds MVDC, the BESS converter holds LVDC; AFE in `droop` with a genset).

## Equations, D = -P_dc / S_dc

Losses at the axis port (`loss_models.md`):

    efficiency curve at dc (default, as the reference model):  P_ac = -P_dc / eta(|P_dc|)  (D >= 0)
    D4.2 loss fit, axis ac:  p_loss = a0 + a1 |p_mvac| + a2 p_mvac^2,
                             p_mvdc = p_mvac - p_loss,   eta_afe = 1 - p_loss / |p_mvac|
    q_cmd = clip(q_prev + clip(q_ref - q_prev, +-rho_q dt), q_min, q_max)
    Q_ac = q_cmd * S_ac                 (reactive power drawn from the AC bus, bookkeeping)
    I_ac = sqrt(P_ac^2 + Q_ac^2) / (sqrt(3) V_ll),  V_ll = ac_voltage_ll_v_nom (default V_base)

Q1 and Q3 efficiencies differ with a `directional` spec. P-loop dynamics in mode `P`: the
reference passes an exact first-order lag with `tau_p_s` (default 0, deviation No. 2).

## Limits

    max(k p_min, p_prev - rho_p dt, -D_I,rev) <= D <= min(k p_max, p_prev + rho_p dt, D_I)
    P_in,max = sqrt((sqrt(3) V_ll k I_ac,max)^2 - Q_ac^2),  D_I = eta(D_I) P_in,max / S_dc
    D_I,rev = DC input that delivers P_in,max to the AC bus (only if p_min < 0)

D_I uses three fixed-point iterations, as in the reference model. k is the overload ratio: with `overload`
(factor, t_on_s, t_period_s; for example 1.5, 60 s, 600 s) k = factor while the overload time
budget lasts, else 1 (`loss_models.md`), in both directions; an exhausted budget locks the
overload until it is fully restored. `flag_overload_limit` is set while the overload is
unavailable and the unit runs at its rating. With `interlock_vdc_window` the window collapses to zero while
v_dc is outside [vdc_min_pu, vdc_max_pu] (`flag_v_window_limit`); without it the window is a
metric (`flag_vdc_window_ok`). Voltage-dependent power limiting near the window edges needs bus
voltage dynamics and is planned for v1.1.

## Parameters

`efficiency`, `efficiency_axis` (`port`: `dc` or `ac`; `quantity`), `p_min_pu` (0; negative for
Q3), `p_max_pu`, `q_ref_pu`, `q_min_pu`, `q_max_pu`, `ramp_p_pu_per_s`, `ramp_q_pu_per_s`,
`i_ac_max_a`, `ac_voltage_ll_v_nom`, `vdc_min_pu`, `vdc_max_pu`, `interlock_vdc_window` (false),
`overload` (none), `tau_p_s` (0), `p_init_pu`, `q_init_pu`. The reference-model `vdc_ref_pu` is the unit
field `v_ref_pu`. Defaults reproduce the reference model.

## Efficiency data of the examples (WP7)

AFE efficiency: proxy from Ghimire 2022 diode-rectifier data; no public MV AFE curve found; to be
replaced when one is available. The curated examples and templates use
`share/data/generic/rectifier/ghimire2022_diode_rectifier_eta_vs_load.csv` as a `pwl_csv_1d` curve on
the AFE rating (`rating_w`), in both power directions (no public inverter-mode data). A diode
rectifier has no switching loss, so the proxy is optimistic for an active front end. The Ghimire
et al. (2022) LV inverter curve was evaluated as the alternative (94 to 95 % at 0.75 to
0.9 pu; too pessimistic for an MV AFE: on the SST vessel without BESS it raises the genset peak to
1.034 pu with 1.51 kWh unserved). Only the efficiency curve was changed; modes, grid forming, ratings
and the overload model are as before (`share/data/generic/SOURCES.md`).

## Not modelled

The averaged dq current model, PLL and grid-forming voltage loop of D4.2 Sec. 4.2.1 and the
DC-link capacitor are planned for v1.1 (deviation No. 3).

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loss_models.py` (Q1/Q3, AC-side loss fit, reverse current cap, overload sequence, window interlock, lag), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.2.1 (MVAC/MVDC AFE converter); L1 power port per deviation No. 3.
