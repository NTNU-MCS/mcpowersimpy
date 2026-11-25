# WP2 loss-fit report: generic efficiency data

Target: efficiency within +-0.3 % absolute at every supplied point (D4.2 Ch. 8). Quadratic: P_loss = a0 + a1 x + a2 x^2, a_i >= 0, x in W or A at the reference port. Model of record: the quadratic if it meets the target, else the table (linear interpolation of the points).

| Dataset | Points | x | Reference | a0 (W) | a1 | a2 | Quadratic max abs error (%) | Quadratic | Model of record | Record max abs error (%) | Source |
|---|---|---|---|---|---|---|---|---|---|---|---|
| afe | 8 | power | output | 1929.4 | 0.00956833 | 9.54704e-10 | 0.186 | pass | quadratic | 0.186 | synthetic, author-defined from common criteria for this component |
| dab | 7 | power | output | 2324.58 | 0.0122513 | 0 | 0.093 | pass | quadratic | 0.093 | synthetic, author-defined from common criteria for this component |
| lvdc_lvac_inverter | 5 | power | output | 1268.07 | 0.0220024 | 3.59371e-09 | 0.158 | pass | quadratic | 0.158 | synthetic, author-defined from common criteria for this component |
| bess_converter | 6 | power | output | 1718.53 | 0.0134565 | 4.89695e-09 | 0.097 | pass | quadratic | 0.097 | synthetic, author-defined from common criteria for this component |

Notes:
- bess_converter: 1 point(s) at x <= 0 not fitted
