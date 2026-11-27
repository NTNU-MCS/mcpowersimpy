# Fuel-cell system with converter (option B)

Module: `mcpowersimpy.plant.producers.fuel_cell_system`. Category: producer. Unit contract:
`unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port
powers + P_int >= 0).

The fuel cell and its isolated LVDC converter as one unit with one LVDC port (D4.2 Sec. 4.3.2,
option B). The stack, BoP, fuel, degradation, states and reference filter are those of
`FuelCell` (`fuel_cell.md`); only the map from the stack current to the port power differs.
Option A is `FuelCell` + `FcLvdcConv`.

## Ports and modes

| Port | Kind |
|---|---|
| `dc` | DC (LVDC) |

| Mode | D4.2 | Behaviour |
|---|---|---|
| `P` (default) | PR | output-power reference p_out* at LVDC |
| `I` | CR | stack-current reference i_fc* with slew rho_I |
| `off` | | no power |

## Equations (L1)

Port power p_out from the stack current i (`system_efficiency`):

    converter:     p_in(p_out) = p_out + P_loss(p_out)   (loss model, D4.2 d0 + d1 p + d2 p^2)
                   p_in(p_out) = p_out / eta(p_out)      (efficiency curve on the output power)
                   P_net(i) = p_in(p_out)                (stack net power after BoP)
    combined_map:  p_out = eta_fc+dcfc(x, k) v_fc(i) i   (D4.2: p_out = eta_fc+dcfc v_fc i_fc)
                   x = p_out / p_rated_w (axis p_out_pu) or x = i (axis i_fc_a)
                   eta = k eta_BoL(x) + (1 - k) eta_EoL(x); without an EoL column
                   eta_EoL = (1 - f) eta_BoL (as the fuel fallback of fuel_cell.md)

    P_dc = -p_out,  P_int = P_gross = v_fc i,  P_loss = P_gross - p_out >= 0

The combined map contains the BoP, so the stack BoP must be `lumped` (validated; D4.2: the BoP
current relation applies when combined data are used). p_out(i) must be non-decreasing on the
usable current range (checked at init). Channels in addition to those of `FuelCell`:
`P_stack_W` (stack net power, the converter input; the gross power for a combined map) and
`eta_sys` = p_out / P_gross.

Converter efficiency in this unit: curves on the output power or loss models only (no current
axis, no voltage-dependent table; use option A for those). Per-unit curves use p_rated_w as the
base (`FcLvdcConv` uses the S_base of its output bus).

## Ratings, limits, fuel and degradation

All refer to p_out at the LVDC port, the system designation of D4.2: `p_rated_w` (rating check
against the maximum p_out of the stack and system efficiency model), `p_min_pu`,
`ramp_p_pu_per_s`, the degradation regimes (p = p_out / p_rated_w), and a fuel `sfc` table (the
system SFC or efficiency vs p_out, so m_dot_H2 LHV eta_sys,H2 = p_out). The `faraday` basis uses
the stack current and gives the same hydrogen flow as option A at the same current.

## Equivalence with option A

With the same stack and the same converter loss model, option A (`FuelCell` in `Vdc` +
`FcLvdcConv` in `P`) and option B (`FuelCellSystem` in `P`, efficiency `converter`) give the same
stack current, LVDC power, loss and hydrogen flow (Faraday basis). A combined map sampled from
option A at 21 points reproduces the stack current within 0.1 %
(`tests/integration/test_fc_chain.py`).

## Parameters

All parameters of `FuelCell` (`fuel_cell.md`) plus:

```yaml
system_efficiency:              # required
  type: converter
  efficiency: {type: quadratic_loss, a0_w: 200, a1: 0.02, a2_per_w: 0.0}
# or
system_efficiency:
  type: combined_map
  file: fc_system_map.csv
  axis: p_out_pu                # default; or i_fc_a
  x_col: x                      # default
  bol_col: eta_bol              # default
  eol_col: null                 # default: EoL fallback
```

## Tests

`tests/unit/test_fuel_cell_system.py` (constant and quadratic converter split, standby, rating at
the port, CR mode, H2 on the output, combined map on the power and current axes, EoL lerp,
rejections), `tests/integration/test_fc_chain.py` (option A against option B),
`tests/unit/test_contract_suite.py`.

## References

- STEESMAT D4.2 Sec. 4.3.2 (combined FC + LVDC map) and Sec. 4.4.
