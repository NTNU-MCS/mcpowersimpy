# Logging, output files and run record

Modules: `mcpowersimpy.io.timeseries`, `mcpowersimpy.io.writers`, `mcpowersimpy.io.run_record`.
Scenario key: `logging` (`docs/modules/scenario_schema.md`). WP1 decision D4.

## Channels

The v1 engine declares every channel before the run (`docs/modules/engine.md`):

- `unit.<u>.<channel>` for the channels of each unit (`Unit.channels`): port powers in W with
  per-unit mirrors (`<port>.P_W`, `<port>.p_pu`; `Q_var`, `q_pu` on AC ports), `P_int_W`,
  `P_loss_W` and the unit metrics; `unit.<u>.flag_limiting`; `unit.<u>.lc_state` (lifecycle
  state code: OFF 0, PRECHARGE 1, READY 2, RUN 3, STOPPING 4, FAULT 5; kpi profile; WP5);
  `P_shed_W`, `P_curtailed_W` for
  units with a shedding or curtailment priority; `P_clipped_W` for units with two or more ports
  and a mode `P` or `I` (transfer clip, `network_balance.md`). A unit must return exactly its declared
  channels at every step; otherwise the run stops.
- `bus.<b>.{v_pu, f_pu (AC), p_residual_w, p_residual_pu, unserved_w, curtailed_w}`,
  `tie.<t>.p_w`, `system.{unserved_power_w, curtailed_power_w, clipped_power_w, reserve_w,
  max_abs_bus_residual_pu}` (`reserve_w`: headroom of the running producers and storage at
  their output ports within the step's window; WP5),
  `solver.{iterations, converged}`, `k`, `t_s`.
- `supervisor.<metric>`: the metrics returned by the supervisor. The present supervisors return
  some metrics only in some branches; such a channel is added when it first appears and is NaN
  at the rows where it was not returned. Declared supervisor channels are planned for WP5.

Values are float64 in SI units (lower-case per-unit mirrors on the S_base of the port's bus).

The run summary holds the KPI book under `kpis.book` (WP5, `docs/modules/kpi_book.md`), computed
from every committed row, independent of the profile and the decimation.

## Profiles

Each profile contains the previous one:

| Profile | Channels |
|---|---|
| `kpi` | `k`, `t_s`; port active powers `unit.<u>.<port>.P_W`; `P_loss_W`; the KPI channels of the unit type (below); `bus.<b>.{p_residual_pu, unserved_w, curtailed_w}`; `system.*`; `pms.*` (state machine, WP4); `solver.converged` |
| `standard` (default) | + per-unit mirrors, `Q_var`, `P_int_W`, all other unit metrics including `flag_limiting`, `P_shed_W`, `P_curtailed_W`, `P_clipped_W`; `bus.<b>.{v_pu, f_pu}`; `tie.*`; `supervisor.*` |
| `full` | + `bus.<b>.p_residual_w`, `solver.iterations` |

KPI channels by unit type (`Unit.kpi_channels`): `ACGeneratorSet` `fuel_flow_kg_s`, `fuel_kg`,
`co2_flow_kg_s`, `co2_kg`; `BatteryPack` `soc`, `soh`; `FuelCell` `sfc_g_per_kwh`, `damage`,
`m_h2_kg`, `n_starts`, `dv_v`, `phi_j`, `k_eol`; `TimeSeriesLoad` `P_demand_W`.

EEMS (WP5): `meas.<signal>` holds the measured value of every signal with a latency or noise
rule (standard profile; `docs/modules/eems_api.md`); `kpis.eems` counts the EEMS commands and
rejections by reason; rejected EEMS commands and executed PMS requests are in `events` with
`source: eems`.

Run-level unit KPIs (`Unit.summary_kpis`, for example the fuel-cell H2 mass, start-ups, voltage
loss, V_decay and Phi_J) are written to `kpis.units.<name>` of the run record; the key is absent
when no unit reports any. Lifecycle events of types with state labels (`Unit.state_labels`, for
example the D4.2 fuel-cell states) carry `from_label` and `to_label`.

`logging.channels` adds the channels matching shell-style patterns to the profile, for example
`["unit.genset1.*", "bus.*.p_residual_w"]`. `logging.decimation` = n records the steps with
k mod n = 0; the run KPIs of the engine still integrate every step.

## Storage and files

The engine stores the selected channels in a preallocated float64 buffer of
ceil(steps / decimation) rows (`io.timeseries.TimeSeries`; `column(name)` returns a column,
`ts[k]` a row as a dict). The command line writes the output folder of a run:

| File | Content |
|---|---|
| `timeseries.parquet` (default) or `timeseries.csv` | one float64 column per channel; CSV with 17 significant digits, `nan` for a supervisor metric not returned; Parquet with the schema metadata key `mcpowersimpy` (below) |
| `run.json` | run record (below) |

The format follows `logging.format`; `mcpowersimpy-run --format csv` overrides it.

`io.writers.read_timeseries(path)` reads both formats into a DataFrame with float64 columns. CSV
is parsed by `pyarrow.csv`, whose float parser is correctly rounded, so every value written with
17 significant digits (including signed zero, subnormals and infinities) is read back
bit-identical; `nan` and empty fields become NaN. The pandas option `float_precision` is not used
(deprecated in pandas 3).

The Parquet schema metadata `mcpowersimpy` (JSON, `io.writers.read_timeseries_metadata`) holds
the record version, scenario name, dt, decimation, the bus bases and the units (name, type,
category), so a Parquet file can be converted between per unit and SI on its own (D4.2 Sec. 3.4).
For CSV the same information is in `run.json`.

## Run record

| Key | Content |
|---|---|
| `record_version` | 2 (WP5; version 1 had no `buses`, `ratings` or `pms_events`) |
| `created_utc`, `wall_time_s` | time of writing (ISO 8601, UTC), run time |
| `software` | package, Python, numpy, pydantic and pyarrow versions, platform |
| `git` | commit and `dirty` flag of the source checkout, or null |
| `scenario` | name, schema version, the scenario file and the bases it extends with SHA-256 over the text with LF line endings |
| `runtime` | dt, steps, seed, fidelity, initialization, solver settings |
| `logging` | profile, format, decimation, channel and row counts, time-series file name |
| `buses` | per bus: `kind`, `v_base_v`, `s_base_va`, `f_base_hz` (null for DC); D4.2 Sec. 3.4 |
| `units` | name, type, category, configured mode, ports, output port and `ratings` of every unit |
| `provenance` | data files read by the units: unit, kind, path, SHA-256 |
| `kpis`, `events`, `pms_events`, `lifecycle_events` | run KPIs and event logs of the engine (`pms_events`: state-machine transitions and step entries, empty without sequences) |

Paths below the working directory are stored relative to it.

Unit `ratings` (`Unit.ratings(buses)`, SI) make a run folder self-contained for post-processing.
Plant units with a `rating_port` give the per-unit window and ramp in W on the S_base of that
port's bus: `rating_port`, `s_base_va`, `p_min_w`, `p_max_w` (delivered power at the rating port
in the unit's own sign convention of `p_min_pu`, `p_max_pu`) and `ramp_w_per_s` (when a ramp is
set). Type additions:

| Type | Rating port | Additional keys |
|---|---|---|
| `ACGeneratorSet` | `ac` | `s_rating_va` (bus S_base if not given), `p_rated_w` (`rated_power_w()`), `engine_rated_power_w` |
| `BatteryPack` | `dc` | `q_nom_ah`, `i_1c_a` = Q_nom / 1 h, `v_nom_v` = OCV(SoC = 0.5), `e_nom_wh` = Q_nom V_nom, `i_discharge_max_a`, `i_charge_max_a` |
| `FuelCell`, `FuelCellSystem` | output port | `p_rated_w`, `p_max_w` (usable maximum), `p_min_w` and `ramp_w_per_s` on `p_rated_w` |
| `AFEMvacMvdcConverter` | `dc` | |
| `DABMvdcLvdcConverter` | `lv` | |
| `LvdcLvacInverter` | `ac` | |
| `DcDcConverter`, `FcLvdcConv` | `dc_out` | |
| `AcTransformer` | `secondary` | |
| `PowerSource` | `terminal` | |

Loads have no ratings.

## Report

`mcpowersimpy-report RUN_DIR` reads either a v1 folder (`run.json` with the Parquet or CSV time
series) or a v0.1 folder (`summary.json`, `timeseries.csv`). The report still uses the v0.1
channel names; for v1 runs it derives them from the port channels (consumer `p_w`, producer and
storage `p_out_w`, storage `p_bus_w`, two-port `p_in_w` and `p_out_w`, `p_loss_w` of every
unit). Its rework is planned for WP5.

## Performance

Generic SST vessel missions, 6 h at dt = 1 s (21 601 steps), `standard` profile, one Windows 11
workstation: C1 12 s (139 channels, 24 MB buffer, 160 MB process peak), C2 15 s (235 channels),
C3 27 s (293 channels, 51 MB buffer, 199 MB process peak); Parquet files 10 to 16 MB, written in
0.5 s. The v0.1 engine kept a list of row dicts (about 1.2 GB for the same mission).

## Verification

`tests/unit/test_timeseries.py` (profile tiers, patterns, buffer, late channels),
`tests/integration/test_logging.py` (nested profiles, decimation with unchanged KPIs, declared
channels enforced, exact Parquet and CSV round trip, run record with an overlay chain and CRLF
input, bus bases and ratings, report on a v1 run), `tests/unit/test_writers.py` (bit-identical
CSV round trip of extreme values, Parquet metadata), `tests/system/test_cli_smoke.py` (command
line run; `pms_events` and bus bases in `run.json`).
