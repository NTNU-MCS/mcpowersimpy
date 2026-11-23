# PEM fuel-cell stack

Module: `mcpowersimpy.plant.producers.fuel_cell`. Category: producer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `dc` | DC |

Modes: `P` (default), `Vdc`, `off`.

## Equations (L1)

Least-squares quadratic fits in the stack current i from the electrical-performance CSV:

    v_fc(i) = clip(a0 + a1 i + a2 i^2, v_min_v, v_max_v)
    P_bop(i) = max(0, b0 + b1 i + b2 i^2),  P_gross = v_fc i,  P_net = max(0, P_gross - P_bop)
    P_dc = -P_net,  P_int = P_gross,  P_loss = min(P_bop, P_gross) >= 0

Degradation and fuel (unchanged from v0.1):

    load = clip(P_net / p_max_w, 0, 1),  damage <- clip(damage + dt_h / t_life(load), 0, 1)
    k_eol = 1 - damage,  SFC = k_eol SFC_BoL(P_net) + (1 - k_eol) SFC_EoL(P_net)

## Limits

Current window [max(0, i_prev - di_max dt), min(i_max_a, i_prev + di_max dt)]; window of P_net
[P_net(i_lo), min(P_net(i_hi), p_rated_w)], with P_net assumed non-decreasing in i.

## Changes from v0.1

The current follows exactly from the solved port power (bracketed root search). v0.1 used
i = P_ref / v_fc(i_prev), so the delivered power differed from the dispatched power. A negative
P_bop of the fit is clipped at 0. The PR and CR modes and the OFF to TRIP state set of D4.2 are
planned for WP3; hydrogen mass flow and the SFC units are reviewed there.

## Data

`electrical_performance` (columns `Stack current [A]`, `Stack voltage [V]`, `Gross power [kW]`,
`Net power [kW]`), `sfc_curve` (`Net Power Output [kW]`, `SFC BoL [g/kWh]`, `SFC EoL [g/kWh]`),
`lifetime_curve` (`Load [%]`, `Expected stack lifetime [h]`). No generic fuel-cell data is
tracked; tests use synthetic tables.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.4 (fuel-cell system).
