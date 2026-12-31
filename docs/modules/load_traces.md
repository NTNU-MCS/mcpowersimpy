# Load traces and the drive chain

Modules: `mcpowersimpy.io.traces` (reading, time alignment, resampling),
`mcpowersimpy.plant.drive_chain` (electrical to shaft power and back),
`mcpowersimpy.plant.consumers.time_series_load` (the load that imports a trace). No dependency on
an external load model: any tool that writes a time-stamped table can drive the loads.

## Scope (D4.2)

- Sec. 6.5, offline import: "time-stamped traces of demanded shaft torque or electrical power
  partitions ... converted to electrical demands per bus"; mechanical to electrical
  tau_shaft, omega_shaft to P_prop(t), or electrical power directly.
- Sec. 4.7.1, propulsion electric load: p_prop,cons = sat(p_prop,dem, p_min, p_max),
  p_prop,unserved = max(0, p_prop,dem - p_prop,cons), drive loss, one load per propulsor.
- Sec. 4.7.2, offline coupling: a precomputed P_prop,dem(t) replayed into the simulator.
  Online co-simulation is planned for a future release (`d42_deviations.md`, No. 24).

## Trace format (`trace_version` 1)

Data file: CSV (`.csv`, header row, comma separated) or Parquet (`.parquet`).

| Column | Content |
|---|---|
| `t_s` | time in s, strictly increasing after sorting (or any numeric column with `time_scale_to_s`; or ISO-8601 strings or a Parquet timestamp with `time_format: iso8601`) |
| `p_e_w[_<p>]` | electrical power at the load terminal, W |
| `p_shaft_w[_<p>]` | shaft power, W |
| `torque_nm[_<p>]` with `speed_rad_s[_<p>]` or `speed_rpm[_<p>]` | shaft torque and speed |

The names are a convention for writers. The importer never relies on them: the scenario names
the columns (`p_col`, `p_cols`, `torque_col`, `speed_col`). `<p>` names a propulsor; one load
unit per propulsor (D4.2 Sec. 4.7.1).

Optional sidecar `<stem>.meta.json` next to the data file:

| Key | Content |
|---|---|
| `trace_version` | 1 |
| `created_utc` | creation time (ISO-8601) |
| `generator` | `{name, version, commit}` of the writing tool |
| `data_file`, `data_sha256` | name and SHA-256 of the data file |
| `time` | `{column, unit}` of the time column |
| `columns` | per column `{quantity, unit, sample}`; `sample` is `zoh` (value held until the next sample, as a step mean) or `point` (instantaneous value) |
| `t_span_s`, `dt_s`, `rows` | time span [t_0, t_end] (the last sample is held to t_end); sample spacing of a regular trace, else null; number of rows |
| `energy_kwh` | per power column (unit `W`), the zero-order-hold integral over `t_span_s` |
| `license`, `source` | license and the generating model with all its parameters |

Writers: `mcpowersimpy.loads.trace_format.write_trace` (CSV with the shortest round-trip decimal
of every float, or Parquet with the sidecar also in the schema metadata under
`mcpowersimpy.trace`). Generators built on it: the segmented mission
(`mission_generator.md`, `mcpowersimpy trace mission`) and the offline mcsimpy bridge
(`mcsimpy_bridge.md`, `mcpowersimpy trace mcsimpy`).

The importer records the sidecar's SHA-256 with the data file in the run provenance and warns
when a `zoh` column is interpolated linearly or a `point` column is held and averaged.

## Import pipeline (`TimeSeriesLoad`)

1. Read the time column and the quantity columns (`pyarrow`; correctly rounded CSV parsing).
   Rows are sorted by time; duplicate times and non-finite values are errors.
2. Time: seconds = `time_scale_to_s` times the column (`time_format: seconds`), or ISO-8601
   (naive times are UTC; seconds from `t_start`, else from the first sample).
   `time_origin: first_sample` subtracts the first time. Then t_q = t - `t_offset_s`.
3. Quantity q per sample: the column (or the sum of `p_cols`) times `power_scale_to_w`; for
   `torque_speed` q = tau omega (omega in rad/s, or r/min times 2 pi / 60). Negative shaft
   power (regeneration) is clipped to 0; the clipped energy is kept as `negative_clipped_j`
   (loads are unidirectional).
4. Resample on step k (t_k, dt), with the interpolant Q (`previous` = `hold`, or `linear`; the end
   value held outside the trace, or 0 with `hold_before_start` / `hold_after_end` false):

       resample: point      q_k = Q(t_k - t_offset_s)                         (v1.0 rule)
       resample: step_mean  q_k = (1/dt) int_{t_k}^{t_k + dt} Q(t - t_offset_s) dt

   The step mean is exact (segment by segment). With `previous` it keeps the trace energy over
   the run window to rounding, for any trace spacing.
5. q_k = max(0, clip(`p_scale` q_k + `p_bias_w`, `p_min_w`, `p_max_w`)), in the trace quantity.
6. Electrical demand: P_dem = q_k for `quantity: electrical`; P_dem = chain^-1(q_k) for shaft
   quantities (below).
7. The network balance saturates P_dem (shedding, commanded limits): P_cons.
   P_unserved = max(0, P_dem - P_cons), and for shaft quantities
   P_shaft,unserved = max(0, q_k - P_shaft) (both 0 when the load is off or not running).
   This per-propulsor unserved power (D4.2 Sec. 4.7.1) applies to sheddable loads
   (`shed_priority` >= 1) and to commanded limits. Otherwise a supply shortfall is booked at the
   bus (`bus.<b>.unserved_w`; `network_balance.md`) and the load keeps its
   demand: P_cons = P_dem, P_unserved = 0.

`coverage` (`warn`, `error`, `ignore`) compares the run horizon with the trace span when the run
starts (held samples cover one more sample spacing).

## Drive chain

`drive_chain` lists the stages from the bus to the shaft, for example an inverter and then an
induction motor (D4.2 Fig. 9; Najjaran and Skjetne 2025). Each stage has an `efficiency`
(`constant`, `pwl_1d`, `pwl_csv_1d` in pu of `rating_w`, or `power_csv_si` in W without
extrapolation), a `basis` and an optional `rating_w` (default `drive_rating_w`, else the bus
S_base). `drive_efficiency` remains the single-stage form (basis `input`, the single-stage drive).

Stage j maps its input power P_j to its output power P_{j+1}:

    basis input:   P_{j+1} = eta_j(P_j) P_j            explicit forward
    basis output:  P_j     = P_{j+1} / eta_j(P_{j+1})  explicit inverse

Use `output` for curves referred to the output power, such as the Ghimire et al. 2022 motor and
inverter curves in `share/data/generic/` ("x = load in % of rated power, taken as output power").
eta is clamped at its end values (Najjaran and Skjetne 2025 hold the efficiency below 5 % load;
the Ghimire tables start at 0.05 pu); there is no standby loss, so P(0) = 0.

On a curve segment eta(y) = a + s y. The implicit directions have exact closed forms:

    basis input, inverse:   s y^2 + a y - P_out = 0   ->  y = 2 P_out / (a + sqrt(a^2 + 4 s P_out))
    basis output, forward:  P_out = (a + s P_out) P_in  ->  P_out = a P_in / (1 - s P_in)

The segment follows from the images of the breakpoints. Each stage must be strictly increasing
(checked at build, in pu: d(eta y)/dy = a + 2 s y > 0 for the input basis, a > 0 for the output
basis); duplicate breakpoints are rejected.

Channels and balance: P_shaft = chain(P_cons), eta_drive = product of the stage efficiencies,
P_loss,drv = P_cons - P_shaft >= 0, P_int = -P_shaft. When a shaft demand is served in full,
P_shaft is the demand q_k itself, so the shaft energy of a run equals the trace energy exactly.
A single `input` stage keeps the single-stage arithmetic (eta P and (1 - eta) P).

## Energy checks

With `resample: step_mean`, `interpolation: previous` and a supply that serves every load:

    sum_k P_shaft,k dt = int_0^{N dt} Q(t) dt
    sum_k P_cons,k dt  = sum_k chain^-1(q_k) dt
    sum_k P_loss,drv,k dt = sum_k (P_cons,k - P_shaft,k) dt

The KPI book reports them per load as `energy.loads.<u>.{terminal_kwh, shaft_kwh,
shaft_demand_kwh, drive_loss_kwh}` (`kpi_book.md`).

## Tests

`tests/unit/test_traces.py` (step means by hand, energy over irregular traces, ISO and Parquet
times, rejection of bad traces, sidecar), `tests/unit/test_drive_chain.py` (both bases by hand,
Ghimire inverter and motor round trip to 1e-12, monotonicity), `tests/unit/test_loads.py`
(v1.0 reader bit for bit on the four generic profiles, shaft and torque/speed quantities,
unserved shaft power when capped, coverage, parameter errors),
`tests/integration/test_trace_import.py` (two propulsors through the chain in a run: energies,
loss closure, bus balance), `tests/unit/test_trace_format.py` (writer: CSV and Parquet read back
bit for bit, sidecar keys, energy, rejected input).

## References

- D4.2 Sec. 4.7.1, 4.7.2, 6.5 and Fig. 9.
- P. Ghimire, M. Zadeh, J. Thorstensen, E. Pedersen, "Data-driven efficiency modeling and
  analysis of all-electric ship powertrain: a comparison of power system architectures", IEEE
  Trans. Transp. Electrific. 8(2) (2022) 1930-1943, Table VIII (motor and inverter models;
  `share/data/generic/SOURCES.md`).
- S. Najjaran, R. Skjetne, "Nested optimal energy scheduling and power allocation for
  zero-emission high-speed passenger vessels", Ocean Engineering 322 (2025) 120223, Sec. 2.3.5
  (inverter and motor efficiency, constant below 5 % load).
