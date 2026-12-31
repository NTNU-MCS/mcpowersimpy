# SST chain start and stop sequences (PMS)

The generic SST chain (AFE, DAB, LVDC hub with BESS and fuel cell, MV and LV loads) started and
stopped by the PMS state machine (`docs/modules/pms_fsm.md`), with the sequences as scenario data:

| File | Mode | Sequence |
|---|---|---|
| `sst_gfm_sequence.yaml` | Grid forming: the AFE forms MVAC (Vf), the DAB holds MVDC from LVDC, the BESS converter holds LVDC, the FC converter follows a power reference | D4.2 Sec. 5.2, Table 2 |
| `sst_gfl_sequence.yaml` | Grid following: a genset forms MVAC through the transformer, the AFE holds MVDC, the DAB follows a power reference | D4.2 Sec. 5.2, Table 3 (stop sequence corrected, deviation No. 17) |

Timeline (both, 200 s): PMS start at 1 s, loads on at 60 s, power requests at 80 s, PMS stop at
150 s. Every unit starts in lifecycle state OFF (GFL: except the genset); lifecycle timers and
step timeouts are synthetic illustrative values.

These are the provided, v1-model versions of the test fixtures
`tests/fixtures/scenarios/systems/sst_gfm_start_stop.yaml` and `sst_gfl_start_stop.yaml` (same
sequences and timeline): battery from Tran et al. (2021) at SOH 92 %, 25 degC, SOC 50 % (242s63p),
BESS DC/DC Ghimire boost and buck, DAB Chen et al. (2023), AFE efficiency from the Ghimire 2022
diode-rectifier curve (proxy; no public MV AFE curve found, to be replaced when one is available;
also applied in inverter operation), and in GFL the v1 genset (Sørensen SFOC shape, Ghimire
generator loss). Data: `share/data/generic/SOURCES.md`, section "v1 generic examples". Both runs are
verified (`docs/verification/examples.md`): ordered transitions, no rejections or timeouts,
balanced at every step.

Project case packs build on these examples with overlays (`extends:`), changing only ratings,
timers and windows.

```bash
mcpowersimpy run @mcpowersimpy/examples/sst_sequences/sst_gfm_sequence.yaml --out outputs/gfm
mcpowersimpy report outputs/gfm
```
