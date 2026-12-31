# AC generator set

Module: `mcpowersimpy.plant.producers.ac_generator_set`. Category: producer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `ac` | AC |

Modes: `Vf` (default, single genset forming the bus), `droop` (load sharing between several
gensets on one AC bus), `P`, `standby`, `off`.

## Equations, D = -P_ac, Q_out = -Q_ac, S_r = rating

    P_stator = r_s (D^2 + Q_out^2) / (S_r v^2)
    P_fixed  = p_fixed_loss_w if D > 0
    P_int    = D + P_stator + P_fixed            (shaft power when P_fixed holds the generator
                                                  core, friction and windage losses)
    P_loss   = P_ac + P_int = P_stator + P_fixed
    m_fuel   = SFOC(x / P_base, x / 1000) x / 3.6e9 kg/s
    m_CO2    = k_CO2 m_fuel                  (k_CO2: co2_kg_per_kg_fuel, else C_F of `fuel`, else 0)
    m_NOx    = SNOx(x / P_base, x / 1000) x / 3.6e9 kg/s   (with a `nox` curve, g/kWh)

Fuel power basis x (`fuel_power_basis`): `electrical` (alias `p_out`, default) x = D;
`mechanical` x = P_int = D / eta_gen, eta_gen = D / (D + P_stator + P_fixed), the conversion of
an engine (shaft) SFOC curve through the generator efficiency. x is both the SFOC lookup argument
and the fuel-flow multiplier. Curves on power in kW use x directly. Curves on load in pu use
x / P_base: with `mechanical`, P_base = `engine_rated_power_w`, which validation requires (no
fallback to the generator rating); with `electrical`, P_base = S_r. Engine data
sheets and the generic SFOC data of `share/data/generic/genset/` (Sørensen et al. 2017, Perkins
4008TAG1A, Zahedi et al. 2014 Table A.1) are on the mechanical basis; Zahedi et al. Table A.2
is on the electrical basis (`share/data/generic/SOURCES.md`).

## Generator loss model `generator_loss`

An alternative to `rs_pu` and `p_fixed_loss_w` (a scenario with `generator_loss` and a non-zero
`rs_pu` or `p_fixed_loss_w` is rejected): a quadratic loss fit in per unit of the generator
rating S_g (`quadratic_loss_pu`; `rating_w`, default S_r), output referred,

    P_gen = S_g (a0 + a1 |D| / S_g + a2 (D / S_g)^2) = a0 S_g + a1 |D| + a2 D^2 / S_g
    P_int = D + P_gen,   P_loss = P_gen,   eta_gen = D / (D + P_gen)

drawn while the genset is in RUN in an active mode (a0 S_g at D = 0, none in `standby`, `off` or
outside RUN). Reactive power is not included in this loss (the source fits are on active power).
With the `mechanical` fuel power basis the engine shaft power is P_int. Channel `P_gen_loss_W`
(only with the model).

With the Ghimire et al. (2022) generator fit (a0 0.00726255, a1 0.0310426, a2 0.0282513 pu;
`share/data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv`, within 0.02 % of the source model
over 5 to 100 % load):

| D / S_g | 0.05 | 0.25 | 0.5 | 0.75 | 1.0 |
|---|---|---|---|---|---|
| P_gen / S_g | 0.00889 | 0.01679 | 0.02985 | 0.04644 | 0.06656 |
| eta_gen (%) | 84.9 | 93.7 | 94.4 | 94.2 | 93.8 |

The fit is in per unit and size independent: the same efficiency applies to a 1 MVA and a
3.5 MVA machine. MW-class generators reach about 96 to 97 %, so the fit is conservative there.
The source model is valid from 5 to 100 % load; below 5 % the quadratic, with its standby loss
a0 (an addition of this repository; the source assumes zero no-load loss), is an extrapolation.
Engine sizing rule used by the generic scenarios: engine rating >= P_gen,rated + P_loss,gen(rated),
rounded up (1 MVA generator: 1.0 + 0.0666 MW -> 1.1 MW).

## Run record

`run.json` unit `ratings` hold per genset `loss_model` (`generator_loss`; `stator_fixed` with a
non-zero `rs_pu` or `p_fixed_loss_w`; `none`: lossless generator, P_int = D), `fuel_power_basis`,
`s_rating_va`, `engine_rated_power_w` (when given) and, with the model, `generator_loss`
(coefficients and the rating used). The run report lists them under "Genset models", so a zero
generator loss is visible.

## Load sharing at L1

Static droop-based load sharing with the governor in droop or isochronous mode. With
delta = (f_ref - f) / f_ref, the per-unit frequency drop below the reference, and P_n the rated power for droop (`p_rated_for_droop_w`, else
`s_rating_va`):

    governor droop:        f = f_nl - (d / 100) (D / P_n) f_ref
                           D = p0 + k delta,  k = P_n / (d / 100),  p0 = k (f_nl - f_ref) / f_ref
    governor isochronous:  f = f_ref,  D = k delta with k = P_n, p0 = 0 (equal per-unit sharing)

The network solves the common delta of all droop units on the bus (`network_balance.md`). The
law is derived from the parameters (`governor`, `speed_droop_percent`, `f_no_load_hz`,
`f_ref_hz`, `p_rated_for_droop_w` or `s_rating_va`) unless the scenario gives an explicit
`droop` law. In a set mixing droop and isochronous gensets, the droop gensets hold their power
at f_ref and the isochronous gensets share the rest; when these reach their limits, the droop
gensets move along their lines. Channels: `f_hz` (static bus frequency from the solved law,
f_ref (1 - (D - p0) / k); f_ref for isochronous units and outside mode `droop`) and `f_cmd_hz`
(droop line evaluated at D; metric). Voltage droop: v = v_ref - s_v / 100 Q_out / Q_r
(metric).

Swing equation, engine lag and governor dynamics (L2) are planned for v1.1 as bus-frequency
dynamics in the solver, because parallel gensets share one bus frequency. An isochronous
load-sharing gain and bias act on these dynamics only; at L1 the isochronous units reach equal
per-unit load at f_ref (the law above). `rated_power_w()` returns P_n for the genset PMS
(`genset_pms.md`).

## Limits (pu of S_base)

    max(0, p_prev - rho_p dt) <= D <= min(p_max, p_prev + rho_p dt, D_cap)
    D_cap = min(sqrt(S_r^2 - Q^2), sqrt((sqrt(3) V I_max)^2 - Q^2))

The lower bound is raised to p_min with `enforce_p_min_when_running`. Non-zero requests
below p_min are not raised to p_min without the flag: a step window cannot express that dead
band, so p_min applies only with the flag. Reactive power: q_cmd (ramped toward q_ref) in mode `P`, the island
balance in `Vf` and `droop`.

## SFOC curves (`plant/producers/sfoc.py`)

`constant` (value, unit g/kWh or kg/kWh), `points` (load pu), `load_pu_csv` (file, load_col,
sfoc_col, load_scale), `power_csv` (file, power_col, sfoc_col, power_scale_to_kw); optional linear
extrapolation at either end. Default without a curve: 200 g/kWh.

## Parameters

`p_min_pu`, `p_max_pu`, `enforce_p_min_when_running`, `q_ref_pu`, `q_min_pu`, `q_max_pu`,
`ramp_p_pu_per_s`, `ramp_q_pu_per_s`, `s_rating_va`, `i_ac_max_a`, `rs_pu`, `p_fixed_loss_w`,
`generator_loss`, `sfoc`, `fuel_power_basis`, `engine_rated_power_w`, `co2_kg_per_kg_fuel` (None: C_F of `fuel`,
else 0), `fuel` (name in `share/data/generic/fuels/fuels.csv`), `lhv_mj_per_kg` (override of the fuel's
LHV), `emission_basis` (`tank_to_wake`, `well_to_wake`, `other`), `nox` (SFOC spec kinds, g/kWh;
adds the channels `nox_flow_kg_s`, `nox_kg`), `f_ref_hz`, `f_no_load_hz`,
`speed_droop_percent`, `governor` (`droop`, `isochronous`), `p_rated_for_droop_w`,
`voltage_droop_percent`, `q_rated_for_droop_var`, initial values, limit-flag tolerances.

## Fuel, emissions and convex fuel models

The fuel of record (`fuel`) sets the CO2 factor and the LHV of the KPI book; a different
`co2_kg_per_kg_fuel` overrides C_F with a build warning, and the run record keeps the factor, its
origin and its basis (`ratings.fuel`; `docs/modules/kpi_book.md`). `fuel_rate_at(p_out_w,
q_out_var)` returns the fuel flow of the plant mapping at a given output (the same equations as
above, at the present bus voltage); `plant.producers.sfoc.fuel_rate_model` builds convex fuel
models from it for EEMS strategies (`docs/modules/sfoc_convex.md`).

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/integration/test_genset_sharing.py` (equal and unequal droops, isochronous, mixed with and without saturation, a saturated droop unit, missing rating), `tests/unit/test_plant_golden.py` (golden values at fixed operating points, a regression reference in `tests/unit/reference/plant_golden.json`), `tests/unit/test_generator_loss.py` (generator loss by hand at 0.05, 0.5 and 1.0 pu, the efficiency table above, rating, standby and off, mechanical fuel on the engine rating, contract sweep, exclusivity, run record and report).

## References

- P. Ghimire, M. Zadeh, J. Thorstensen, E. Pedersen, "Data-driven efficiency modeling and
  analysis of all-electric ship powertrain: a comparison of power system architectures", IEEE
  Trans. Transp. Electrific. 8(2) (2022) 1930-1943, doi:10.1109/TTE.2021.3123886, Table VIII
  (generator efficiency model; fit in `share/data/generic/SOURCES.md`).

- Not specified in D4.2 Ch. 4; generator model of the generic SST vessel examples.
- T. I. Bø et al., "Marine vessel and power plant system simulator", IEEE Access 3 (2015)
  2065-2079, doi:10.1109/ACCESS.2015.2496122 (model reference).
