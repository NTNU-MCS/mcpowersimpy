# Convex fuel models for EEMS strategies

Module: `mcpowersimpy.plant.producers.sfoc` (`fuel_rate_model`, `ConvexFuelModel`,
`lower_hull`); `ACGeneratorSet.fuel_rate_at`; `EemsIO.fuel_model(role, method)`. WP5.

## Why

A strategy that distributes load over gensets by minimising the sum of their fuel rates, or an
LP or convex program over a horizon, assumes that the fuel rate F(P) of each genset is convex in
its output P. Convexity concerns F(P) = SFOC(P) P / 3.6e9 (kg/s with P in W and SFOC in g/kWh),
not SFOC(P). Measured curves need not give a convex F: the Sørensen et al. (2017)
variable-speed curve (`data/generic/genset/sfoc_sorensen2017_hml400kw_variable_speed.csv`) has
two shallow local minima of SFOC (about 110 to 125 kW and 325 kW) and its lowest value at 400 kW.
The plant model keeps the curve as measured; a convex strategy uses a convexified or smoothed
model of it.

## Models

The model samples the plant's own mapping `fuel_rate_at(P)`: the stator and fixed losses, the
fuel power basis (`p_out`, `electrical`, `p_internal`, `mechanical` with the engine rating) and
the SFOC curve, exactly as in `ACGeneratorSet.commit` (checked to 1e-14), on n + 1 equidistant
outputs over the window [p_min_w, p_max_w]. Default window: from the larger of p_min_pu S_r and
the first point of the SFOC data (an extrapolation below the data is not a measurement) to
p_max_pu S_r.

| Method | Model | Properties |
|---|---|---|
| `hull` (default) | lower convex envelope of the samples (Andrew's monotone chain), piecewise linear | convex; equal to the plant at its vertices, below it elsewhere; `segments()` gives the LP epigraph form F >= s_i P + c_i |
| `quadratic` | least squares F = a + b P + c P^2 with c >= 0 (the quadratic fuel-rate form of Zahedi et al. 2014); with c < 0 unconstrained, the linear fit | convex and smooth; may lie above or below the plant |

`max_dev_g_per_kwh` reports the largest gap |SFOC_model - SFOC_plant| over the samples.

The hull is the model of record. It lies on or below the plant curve, so a strategy that plans
with it under-predicts the fuel by up to `max_dev_g_per_kwh` times the energy (the run itself
uses the measured curve, so the KPIs are not affected).

## Sørensen variable-speed curve

400 kVA genset with the curve on the electrical basis, window 30 to 400 kW, 1 kW samples:

| Quantity | Value |
|---|---|
| Hull vertices | 30, 90, 400 kW |
| Largest gap (hull) | 13.6 g/kWh at 175 kW (plant 220.3, hull 206.7 g/kWh) |
| Hull SFOC at 110, 325, 400 kW | 215.3, 200.1, 198.6 g/kWh (plant 218.0, 200.9, 198.6) |
| Quadratic fit | c < 0 unconstrained, so linear; largest gap 21.8 g/kWh |

The largest hull gap, 13.6 g/kWh at 175 kW, is about 6 % of the measured SFOC there (220.3 g/kWh).
The quadratic falls back to a linear fit for this curve (gap 21.8 g/kWh) and is not recommended
for it.

The hull SFOC decreases monotonically over the window (no interior minimum): with the hull, the
cheapest loading of this engine is its maximum, and the two measured minima disappear. Strategies
that need the measured minima (for example a loading rule at the minimum SFOC) use the plant curve
directly.

## Use

```python
model = io.fuel_model("genset")             # hull, cached per role and settings
f = model.fuel_rate(250e3)                  # kg/s
cuts = model.segments()                     # [(slope kg/J, intercept kg/s), ...] for an LP
```

No optimised strategy is part of the core; strategies come as plugins
(`docs/modules/eems_api.md`).

`AverageFuelStrategicLoadingPms` (baseline) evaluates the SFOC curve itself on the electrical
output on the generator rating; it does not use `fuel_power_basis` and `engine_rated_power_w`.
This is a known limitation of the baseline (it affects no tracked scenario, all of which use the
electrical basis).

## Verification

`tests/unit/test_sfoc_convex.py`: hull by hand (points above and on the chord dropped); Sørensen
hull below the plant, slopes non-decreasing, no interior SFOC minimum where the plant has two,
vertices and largest gap as above, plant curve unchanged; quadratic fit of a constant SFOC (linear
F, zero intercept); `fuel_rate_at` equal to the plant's fuel flow on the electrical and the
mechanical basis; `EemsIO.fuel_model` cached and rejected for a non-genset role.

## References

- A. J. Sørensen, R. Skjetne, T. Bø, M. R. Miyazaki, T. A. Johansen, I. B. Utne and E. Pedersen,
  "Toward safer, smarter, and greener ships: using hybrid marine power plants", IEEE
  Electrification Magazine 5(3): 68-73, 2017, doi:10.1109/MELE.2017.2718861, Fig. 7(b).
- B. Zahedi, L. E. Norum and K. B. Ludvigsen, "Optimized efficiency of all-electric ships by dc
  hybrid power systems", Journal of Power Sources 255: 341-354, 2014 (quadratic fuel-rate form;
  `data/generic/SOURCES.md`).
- A. M. Andrew, "Another efficient algorithm for convex hulls in two dimensions", Information
  Processing Letters 9(5): 216-219, 1979.
