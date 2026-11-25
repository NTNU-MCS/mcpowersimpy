# WP2 loss-fit report: generic efficiency data

Target: efficiency within +-0.3 % absolute at every supplied point (D4.2 Ch. 8). Quadratic: P_loss = a0 + a1 x + a2 x^2, a_i >= 0, x in W or A at the reference port. Model of record: the quadratic if it meets the target, else the table (linear interpolation of the points).

| Dataset | Points | x | Reference | a0 (W) | a1 | a2 | Quadratic max abs error (%) | Quadratic | Model of record | Record max abs error (%) | Source |
|---|---|---|---|---|---|---|---|---|---|---|---|
| afe | 8 | power | output | 1929.4 | 0.00956833 | 9.54704e-10 | 0.186 | pass | quadratic | 0.186 | synthetic, author-defined from common criteria for this component |
| dab | 7 | power | output | 2324.58 | 0.0122513 | 0 | 0.093 | pass | quadratic | 0.093 | synthetic, author-defined from common criteria for this component |
| lvdc_lvac_inverter | 5 | power | output | 1268.07 | 0.0220024 | 3.59371e-09 | 0.158 | pass | quadratic | 0.158 | synthetic, author-defined from common criteria for this component |
| bess_converter | 6 | power | output | 1718.53 | 0.0134565 | 4.89695e-09 | 0.097 | pass | quadratic | 0.097 | synthetic, author-defined from common criteria for this component |
| ghimire2022_generator | 20 | power | output | 7262.52 | 0.0310429 | 2.82511e-08 | 0.017 | pass | quadratic | 0.017 | Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW) |
| ghimire2022_motor | 20 | power | output | 18462.9 | 0 | 2.78717e-08 | 0.064 | pass | quadratic | 0.064 | Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW) |
| ghimire2022_buck_charging | 20 | power | output | 490.84 | 0.00652481 | 7.98951e-08 | 0.055 | pass | quadratic | 0.055 | Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW) |
| ghimire2022_boost_discharging | 20 | power | output | 428.597 | 0.00242836 | 8.38262e-08 | 0.049 | pass | quadratic | 0.049 | Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW) |
| ghimire2022_inverter | 20 | power | output | 4922.07 | 0.00531659 | 5.96647e-08 | 0.035 | pass | quadratic | 0.035 | Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW) |
| ghimire2022_diode_rectifier | 20 | power | output | 6.19076 | 0.00288629 | 1.91511e-08 | 0.003 | pass | quadratic | 0.003 | Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW) |
| dab_chen2023_forward_mv_to_lv | 10 | power | output | 1075.2 | 0 | 6.59279e-08 | 0.950 | fail | table | 0.000 | Chen et al. 2023, Fig. 18 (digitised; 200 kW prototype) |
| dab_chen2023_reverse_lv_to_mv | 10 | power | output | 1820.55 | 0 | 2.92365e-08 | 1.450 | fail | table | 0.000 | Chen et al. 2023, Fig. 18 (digitised; 200 kW prototype) |

Notes:
- bess_converter: 1 point(s) at x <= 0 not fitted
