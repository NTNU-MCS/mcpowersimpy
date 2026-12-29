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

| Mode | D4.2 | Behavior |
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

Ratings and limits refer to p_out at the LVDC port, the system designation of D4.2:
`p_rated_w` (rating check against the maximum p_out of the stack and system efficiency model),
`p_min_pu`, `ramp_p_pu_per_s`.

The fuel `sfc` table and the degradation load regimes refer to the reference power P_ref, set by
`fuel.power_ref`:

| `power_ref` | P_ref | Rated value P_ref,rated (per-unit base) | Default for |
|---|---|---|---|
| `stack` | stack net power, the converter input p_in(p_out); for a combined map the gross power | P_ref at the rated output p_rated_w (BoL) | `converter` |
| `output` | p_out at the LVDC port | p_rated_w | `combined_map` |

    m_dot_H2 = P_ref SFC(P_ref) / 3.6e9 [kg/s],  eta_net = 1000 / (LHV SFC) (efficiency on P_ref)
    p = P_ref / P_ref,rated  (voltage-decay regimes and transient |dp|; hours_at_load on
                              p_max_w scaled by P_ref,rated / p_rated_w)

The default follows the source data: a stack efficiency curve (FC net output before the
converter, as in the generic data) with a converter model; a combined map includes the
converter, so its efficiency refers to the output. The rated point of the voltage-decay EoL
reference (v_cell_ref) is the stack current at the rated output in both cases. The `faraday`
basis uses the stack current (P_ref only for the regimes and `eta_net`).

With `stack`, option B equals option A with the same stack and converter model when the option-A
stack is rated at P_ref,rated: same stack current, hydrogen flow, voltage decay and k_eol
(`tests/integration/test_fc_chain.py`, within 1e-9).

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
fuel:                           # as FuelCell, plus for basis sfc:
  power_ref: null               # stack | output; default stack (converter), output (combined_map)
```

## Generic scenarios

`tests/fixtures/scenarios/units/fuel_cell_system_cr.yaml` (CR steps through the 10 s reference filter)
and `tests/fixtures/scenarios/subsystems/fc_system_bess_trip.yaml` (the option-B counterpart of `fc_bess_lvdc_trip.yaml`)
use the generic stack of `fuel_cell.md` and the Ghimire et al. 2022 boost converter (quadratic
loss fit on 100 kW: a0 = 42.86 W, a1 = 0.00242875, a2 = 8.38259e-7 1/W; curve of record for the
FC converter). The efficiency curve of Najjaran and Skjetne 2025 is the FC net efficiency
before the converter and refers to the stack net power (`power_ref` default `stack`) on the
100 kW stack rating; `p_rated_w` = 92 551.947 W is the LVDC output at that stack rating. At 60 kW
the two trip scenarios have the same stack current (90.30 A), stack power (63.21 kW) and
hydrogen flow (3.386 kg/h).

## Tests

`tests/unit/test_fuel_cell_system.py` (constant and quadratic converter split, standby, rating at
the port, CR mode, H2 on the output, combined map on the power and current axes, EoL lerp,
rejections), `tests/integration/test_fc_chain.py` (option A against option B),
`tests/unit/test_contract_suite.py`, `tests/system/test_fuel_cell_scenarios.py` (generic scenarios).

## References

- STEESMAT D4.2 Sec. 4.3.2 (combined FC + LVDC map) and Sec. 4.4.
- Ghimire P., Zadeh M., Thorstensen J., Pedersen E. (2022). IEEE Trans. Transp. Electrific. 8(2):
  1930-1943, Table VIII (boost converter).
- Najjaran S., Skjetne R. (2025). Ocean Eng. 322: 120223, Fig. 2.
