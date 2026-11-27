from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")  # the report only writes files; no GUI backend (Tk) is needed
import matplotlib.pyplot as plt
import pandas as pd

# Unit types whose single port delivers the fuel-cell net power (selected by type, not name).
FUEL_CELL_TYPES = ("FuelCell", "FuelCellSystem")

# ---------------------------------------------------------------------------
# Basic I/O helpers
# ---------------------------------------------------------------------------


def _read_summary(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        obj = json.load(f)
    return obj.get("summary", obj)


def _read_v1_run(output_dir: Path) -> tuple[pd.DataFrame, dict[str, Any]] | None:
    """Time series and summary of a v1 run (``run.json``), or None for a v0.1 output folder.

    The report still reads the v0.1 channel names (its rework is planned for WP5). For a v1
    run they are derived from the port channels (sign: v1 port power is positive into the unit):

    - consumers: ``p_w`` = sum of port powers;
    - single-port producers and storage: ``p_out_w`` = -P; storage also ``p_bus_w`` = -P;
    - two-ports: ``p_in_w`` = P at the input port, ``p_out_w`` = -P at the output port;
    - every unit: ``p_loss_w`` = ``P_loss_W`` (for a consumer the loss of its drive or
      conversion; zero for an ideal load);
    - fuel-cell types (``FuelCell``, ``FuelCellSystem``, by type, not by name):
      ``p_fc_net_w`` = -P at the unit port (net power delivered).
    """
    run_path = output_dir / "run.json"
    if not run_path.exists():
        return None
    record = json.loads(run_path.read_text(encoding="utf-8"))
    log = record.get("logging", {})
    ts_path = output_dir / str(log.get("file") or "timeseries.parquet")
    df = pd.read_parquet(ts_path) if ts_path.suffix == ".parquet" else pd.read_csv(ts_path)
    extra: dict[str, pd.Series] = {}
    for u in record.get("units", []):
        name, ports = u["name"], list(u["ports"])
        col = {port: f"unit.{name}.{port}.P_W" for port in ports}
        if not all(c in df.columns for c in col.values()):
            continue
        if u["category"] == "consumer":
            extra[f"unit.{name}.p_w"] = sum(df[c] for c in col.values())
        elif len(ports) == 1:
            extra[f"unit.{name}.p_out_w"] = -df[col[ports[0]]]
            if u["category"] == "storage":
                extra[f"unit.{name}.p_bus_w"] = -df[col[ports[0]]]
        else:
            out = u["output_port"]
            inp = next(port for port in ports if port != out)
            extra[f"unit.{name}.p_out_w"] = -df[col[out]]
            extra[f"unit.{name}.p_in_w"] = df[col[inp]]
        if f"unit.{name}.P_loss_W" in df.columns:
            extra[f"unit.{name}.p_loss_w"] = df[f"unit.{name}.P_loss_W"]
        if u.get("type") in FUEL_CELL_TYPES and len(ports) == 1:
            extra[f"unit.{name}.p_fc_net_w"] = -df[col[ports[0]]]
    extra = {k: v for k, v in extra.items() if k not in df.columns}
    if extra:
        df = pd.concat([df, pd.DataFrame(extra)], axis=1)
    rt = record.get("runtime", {})
    summary = {
        "scenario": record.get("scenario", {}).get("name", ""),
        "engine": "v1",
        "dt": float(rt.get("dt_s", 1.0)) * int(log.get("decimation", 1)),
        "steps": rt.get("steps"),
        "seed": rt.get("seed"),
        "provenance": record.get("provenance", []),
        "kpis": record.get("kpis", {}),
    }
    return df, summary


def _has_cols(df: pd.DataFrame, cols: list[str]) -> bool:
    return all(c in df.columns for c in cols)


def _to_numeric(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series([0.0] * len(df), index=df.index)
    return pd.to_numeric(df[col], errors="coerce").fillna(0.0)


def _find_cols(
    df: pd.DataFrame, prefix: str = "", suffix: str = "", contains: str = ""
) -> list[str]:
    cols: list[str] = []
    for c in df.columns:
        if prefix and not c.startswith(prefix):
            continue
        if suffix and not c.endswith(suffix):
            continue
        if contains and contains not in c:
            continue
        cols.append(c)
    return cols


def _first_existing_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def _format_float(x: Any, digits: int = 4) -> str:
    try:
        return f"{float(x):.{digits}f}"
    except (TypeError, ValueError):
        return str(x)


def _integrate_power_kwh(
    df: pd.DataFrame,
    col: str | None,
    dt_s: float,
    *,
    mode: str = "positive",
) -> float:
    """
    Integrate a power column to energy [kWh].

    mode:
      positive: integrate max(p, 0)
      negative: integrate -min(p, 0)
      signed:   integrate p
      abs:      integrate |p|

    The 'negative' and 'abs' modes are useful for signed port variables.
    """
    if col is None or col not in df.columns:
        return 0.0

    s = _to_numeric(df, col)

    if mode == "positive":
        s = s.clip(lower=0.0)
    elif mode == "negative":
        s = -s.clip(upper=0.0)
    elif mode == "signed":
        pass
    elif mode == "abs":
        s = s.abs()
    else:
        raise ValueError(f"Unknown integration mode: {mode}")

    return float((s.sum() * float(dt_s)) / 3_600_000.0)


def _integrate_conditional_power_kwh(
    df: pd.DataFrame,
    col: str,
    dt_s: float,
    mask: pd.Series,
    mode: str = "positive",
) -> float:
    """
    Integrate power over a condition mask.

    mode:
      positive -> integrate max(p, 0)
      negative -> integrate max(-p, 0)
      abs      -> integrate abs(p)
      raw      -> integrate p
    """
    if col not in df.columns:
        return 0.0

    s = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    s = s[mask]

    if mode == "positive":
        s = s.clip(lower=0.0)
    elif mode == "negative":
        s = -s.clip(upper=0.0)
    elif mode == "abs":
        s = s.abs()
    elif mode == "raw":
        pass
    else:
        raise ValueError(f"Unsupported integration mode: {mode}")

    return float((s.sum() * dt_s) / 3_600_000.0)


def _integrate_flow_kg(df: pd.DataFrame, col: str, dt_s: float) -> float:
    if col not in df.columns:
        return 0.0
    s = _to_numeric(df, col).clip(lower=0.0)
    return float(s.sum() * float(dt_s))


# ---------------------------------------------------------------------------
# Column discovery
# ---------------------------------------------------------------------------


def _load_power_cols(df: pd.DataFrame) -> list[str]:
    return [
        c
        for c in df.columns
        if c.startswith("unit.") and c.endswith(".p_w") and "load" in c.lower()
    ]


def _genset_output_cols(df: pd.DataFrame) -> list[str]:
    return [
        c
        for c in df.columns
        if c.startswith("unit.") and c.endswith(".p_out_w") and "genset" in c.lower()
    ]


def _fuel_cell_output_cols(df: pd.DataFrame) -> list[str]:
    """Net output of the fuel cells. v1 runs: ``p_fc_net_w`` of the fuel-cell types only (an FC
    converter named ``fc_*`` is not counted twice); v0.1 folders: the name-based selection."""
    typed = [c for c in df.columns if c.startswith("unit.") and c.endswith(".p_fc_net_w")]
    if typed:
        return typed
    cols: list[str] = []
    for c in df.columns:
        cl = c.lower()
        if not c.startswith("unit."):
            continue
        if "fc" not in cl and "fuel_cell" not in cl and "fuelcell" not in cl:
            continue
        if c.endswith((".p_out_w", ".p_net_w", ".p_fc_net_w", ".p_bus_w")):
            if "loss" not in cl and "flow" not in cl:
                cols.append(c)
    return cols


def _loss_cols(df: pd.DataFrame) -> list[str]:
    return [
        c
        for c in df.columns
        if c.startswith("unit.")
        and (
            c.endswith(".p_loss_w")
            or c.endswith(".p_stator_loss_w")
            or c.endswith(".p_fixed_loss_w")
        )
    ]


# ---------------------------------------------------------------------------
# Extended KPIs
# ---------------------------------------------------------------------------


def _compute_extended_energy_kpis(df: pd.DataFrame, summary: dict[str, Any]) -> dict[str, float]:
    """
    Extra energy/fuel/emission KPIs for the report.

    These are post-processing KPIs. They do not change the simulation result.
    """
    dt_s = float(summary.get("dt", 0.0))
    base_kpis = summary.get("kpis", {})
    out: dict[str, float] = {}

    # Requested load energy.
    # Load modules should normally report positive requested demand in `.p_w`.
    # For backward compatibility with older runs where load `.p_w` was logged
    # as signed bus injection, use absolute energy here.
    total_requested_load_energy_kwh = sum(
        _integrate_power_kwh(df, c, dt_s, mode="abs") for c in _load_power_cols(df)
    )

    total_unserved_energy_kwh = float(base_kpis.get("total_unserved_energy_kwh", 0.0))
    estimated_served_load_energy_kwh = max(
        0.0,
        total_requested_load_energy_kwh - total_unserved_energy_kwh,
    )

    out["total_requested_load_energy_kwh"] = total_requested_load_energy_kwh
    out["total_unserved_energy_kwh"] = total_unserved_energy_kwh
    out["estimated_served_load_energy_kwh"] = estimated_served_load_energy_kwh

    # Electrical source outputs.
    total_genset_electric_energy_kwh = sum(
        _integrate_power_kwh(df, c, dt_s, mode="positive") for c in _genset_output_cols(df)
    )
    total_fc_electric_energy_kwh = sum(
        _integrate_power_kwh(df, c, dt_s, mode="positive") for c in _fuel_cell_output_cols(df)
    )

    bess_out_col = _first_existing_col(df, ["unit.lvdc_ess_conv.p_out_w"])
    bess_pack_col = _first_existing_col(df, ["unit.battery_pack.p_bus_w"])

    bess_converter_discharge_energy_kwh = 0.0
    bess_converter_charge_energy_kwh = 0.0
    if bess_out_col is not None:
        bess_converter_discharge_energy_kwh = _integrate_power_kwh(
            df, bess_out_col, dt_s, mode="positive"
        )
        bess_converter_charge_energy_kwh = _integrate_power_kwh(
            df, bess_out_col, dt_s, mode="negative"
        )

    battery_discharge_energy_kwh = 0.0
    battery_charge_energy_kwh = 0.0
    if bess_pack_col is not None:
        battery_discharge_energy_kwh = _integrate_power_kwh(
            df, bess_pack_col, dt_s, mode="positive"
        )
        battery_charge_energy_kwh = _integrate_power_kwh(df, bess_pack_col, dt_s, mode="negative")

    total_electrical_source_output_energy_kwh = (
        total_genset_electric_energy_kwh
        + total_fc_electric_energy_kwh
        + bess_converter_discharge_energy_kwh
    )

    out["total_genset_electric_energy_kwh"] = total_genset_electric_energy_kwh
    out["total_fc_electric_energy_kwh"] = total_fc_electric_energy_kwh
    out["bess_converter_discharge_energy_kwh"] = bess_converter_discharge_energy_kwh
    out["bess_converter_charge_energy_kwh"] = bess_converter_charge_energy_kwh
    out["bess_converter_net_discharge_energy_kwh"] = (
        bess_converter_discharge_energy_kwh - bess_converter_charge_energy_kwh
    )
    out["battery_discharge_energy_kwh"] = battery_discharge_energy_kwh
    out["battery_charge_energy_kwh"] = battery_charge_energy_kwh
    out["battery_net_discharge_energy_kwh"] = (
        battery_discharge_energy_kwh - battery_charge_energy_kwh
    )
    out["total_electrical_source_output_energy_kwh"] = total_electrical_source_output_energy_kwh

    if total_electrical_source_output_energy_kwh > 1.0e-12:
        out["estimated_served_load_to_source_efficiency_percent"] = (
            100.0 * estimated_served_load_energy_kwh / total_electrical_source_output_energy_kwh
        )
    else:
        out["estimated_served_load_to_source_efficiency_percent"] = 0.0

    if total_genset_electric_energy_kwh > 1.0e-12:
        out["requested_load_to_genset_output_ratio_percent"] = (
            100.0 * total_requested_load_energy_kwh / total_genset_electric_energy_kwh
        )
    else:
        out["requested_load_to_genset_output_ratio_percent"] = 0.0

    # Fuel and CO2.
    fuel_flow_cols = [
        c for c in df.columns if c.startswith("unit.") and c.endswith(".fuel_flow_kg_s")
    ]
    co2_flow_cols = [
        c for c in df.columns if c.startswith("unit.") and c.endswith(".co2_flow_kg_s")
    ]

    total_fuel_kg = sum(_integrate_flow_kg(df, c, dt_s) for c in fuel_flow_cols)
    total_co2_kg = sum(_integrate_flow_kg(df, c, dt_s) for c in co2_flow_cols)

    out["total_fuel_kg"] = total_fuel_kg
    out["total_co2_kg"] = total_co2_kg
    h2_flow_cols = [c for c in df.columns if c.startswith("unit.") and c.endswith(".mdot_h2_kg_s")]
    out["total_h2_kg"] = sum(_integrate_flow_kg(df, c, dt_s) for c in h2_flow_cols)

    if total_requested_load_energy_kwh > 1.0e-12:
        out["specific_fuel_g_per_kwh_requested_load"] = (
            1000.0 * total_fuel_kg / total_requested_load_energy_kwh
        )
        out["specific_co2_g_per_kwh_requested_load"] = (
            1000.0 * total_co2_kg / total_requested_load_energy_kwh
        )
    else:
        out["specific_fuel_g_per_kwh_requested_load"] = 0.0
        out["specific_co2_g_per_kwh_requested_load"] = 0.0

    if estimated_served_load_energy_kwh > 1.0e-12:
        out["specific_fuel_g_per_kwh_served_load"] = (
            1000.0 * total_fuel_kg / estimated_served_load_energy_kwh
        )
        out["specific_co2_g_per_kwh_served_load"] = (
            1000.0 * total_co2_kg / estimated_served_load_energy_kwh
        )
    else:
        out["specific_fuel_g_per_kwh_served_load"] = 0.0
        out["specific_co2_g_per_kwh_served_load"] = 0.0

    # Component losses.
    total_logged_loss_energy_kwh = sum(
        _integrate_power_kwh(df, c, dt_s, mode="positive") for c in _loss_cols(df)
    )
    out["total_logged_loss_energy_kwh"] = total_logged_loss_energy_kwh

    if total_electrical_source_output_energy_kwh > 1.0e-12:
        out["logged_loss_share_percent"] = (
            100.0 * total_logged_loss_energy_kwh / total_electrical_source_output_energy_kwh
        )
    else:
        out["logged_loss_share_percent"] = 0.0

    # BESS cycling proxy.
    battery_throughput_kwh = battery_discharge_energy_kwh + battery_charge_energy_kwh
    out["battery_throughput_energy_kwh"] = battery_throughput_kwh

    return out


def _run_status(summary: dict[str, Any]) -> tuple[str, list[str]]:
    kpis = summary.get("kpis", {})
    issues: list[str] = []

    if float(kpis.get("total_unserved_energy_kwh", 0.0)) > 1.0e-9:
        issues.append("unserved load detected")
    if float(kpis.get("residual_violation_duration_s", 0.0)) > 0.0:
        issues.append("bus residual violation detected")
    if float(kpis.get("constraint_flag_duration_s", 0.0)) > 0.0:
        issues.append("constraint/limit flag active")

    if issues:
        return "ATTENTION", issues
    return "PASS", ["no unserved load, no residual violation, and no hard constraint flag detected"]


# ---------------------------------------------------------------------------
# Power-flow report
# ---------------------------------------------------------------------------


def _stage_energy_row(
    df: pd.DataFrame,
    dt_s: float,
    stage: str,
    p_in_col: str | None,
    p_out_col: str | None,
    p_loss_col: str | None,
    *,
    p_in_mode: str = "positive",
    p_out_mode: str = "positive",
    p_loss_mode: str = "positive",
) -> dict[str, Any]:
    e_in = _integrate_power_kwh(df, p_in_col, dt_s, mode=p_in_mode) if p_in_col else 0.0
    e_out = _integrate_power_kwh(df, p_out_col, dt_s, mode=p_out_mode) if p_out_col else 0.0
    e_loss = _integrate_power_kwh(df, p_loss_col, dt_s, mode=p_loss_mode) if p_loss_col else 0.0

    if e_loss <= 1.0e-12 and e_in > 0.0 and e_out > 0.0:
        e_loss = max(0.0, e_in - e_out)

    eta = 100.0 * e_out / e_in if e_in > 1.0e-12 else 0.0

    return {
        "stage": stage,
        "p_in_col": p_in_col or "",
        "p_out_col": p_out_col or "",
        "p_loss_col": p_loss_col or "",
        "energy_in_kwh": e_in,
        "energy_out_kwh": e_out,
        "loss_energy_kwh": e_loss,
        "efficiency_percent": eta,
    }


def _bidirectional_two_port_row(
    df: pd.DataFrame,
    dt_s: float,
    stage: str,
    port_a_col: str,
    port_b_col: str,
    p_loss_col: str | None,
) -> dict[str, Any]:
    """
    Build a direction-independent energy row for signed two-port variables.

    Negative port power means energy drawn from that bus into the converter.
    Positive port power means energy delivered from converter to that bus.
    """
    pa = _to_numeric(df, port_a_col)
    pb = _to_numeric(df, port_b_col)

    p_in = (-pa.clip(upper=0.0)) + (-pb.clip(upper=0.0))
    p_out = pa.clip(lower=0.0) + pb.clip(lower=0.0)

    e_in = float((p_in.sum() * dt_s) / 3_600_000.0)
    e_out = float((p_out.sum() * dt_s) / 3_600_000.0)
    e_loss = _integrate_power_kwh(df, p_loss_col, dt_s, mode="positive") if p_loss_col else 0.0

    if e_loss <= 1.0e-12 and e_in > 0.0 and e_out > 0.0:
        e_loss = max(0.0, e_in - e_out)

    eta = 100.0 * e_out / e_in if e_in > 1.0e-12 else 0.0

    return {
        "stage": stage,
        "p_in_col": f"signed ports: {port_a_col}, {port_b_col}",
        "p_out_col": f"signed ports: {port_a_col}, {port_b_col}",
        "p_loss_col": p_loss_col or "",
        "energy_in_kwh": e_in,
        "energy_out_kwh": e_out,
        "loss_energy_kwh": e_loss,
        "efficiency_percent": eta,
    }


def _build_bess_dc_dc_power_flow_rows(df: pd.DataFrame, dt_s: float) -> list[dict[str, Any]]:
    """
    Build physically meaningful BESS DC/DC power-flow rows.

    The BESS DC/DC converter can operate in two directions:
      discharge: BESS -> LVDC
      charge:    LVDC -> BESS

    A single combined row can give misleading efficiency when both charge
    and discharge occur in the same run. Therefore, report them separately.
    """
    p_out_col = "unit.lvdc_ess_conv.p_out_w"
    p_in_col = "unit.lvdc_ess_conv.p_in_w"
    p_loss_col = "unit.lvdc_ess_conv.p_loss_w"
    batt_col = "unit.battery_pack.p_bus_w"

    if p_out_col not in df.columns:
        return []

    p_out = pd.to_numeric(df[p_out_col], errors="coerce").fillna(0.0)

    discharge_mask = p_out > 1.0
    charge_mask = p_out < -1.0

    rows: list[dict[str, Any]] = []

    # Discharge: battery side input -> LVDC output
    if discharge_mask.any():
        e_in = _integrate_conditional_power_kwh(df, p_in_col, dt_s, discharge_mask, mode="positive")
        if e_in <= 1.0e-12 and batt_col in df.columns:
            e_in = _integrate_conditional_power_kwh(
                df, batt_col, dt_s, discharge_mask, mode="positive"
            )

        e_out = _integrate_conditional_power_kwh(
            df, p_out_col, dt_s, discharge_mask, mode="positive"
        )
        e_loss = _integrate_conditional_power_kwh(
            df, p_loss_col, dt_s, discharge_mask, mode="positive"
        )

        if e_loss <= 1.0e-12 and e_in > 0.0 and e_out > 0.0:
            e_loss = max(0.0, e_in - e_out)

        eta = 100.0 * e_out / e_in if e_in > 1.0e-12 else 0.0

        rows.append(
            {
                "stage": "BESS DC/DC converter — discharge",
                "p_in_col": p_in_col if p_in_col in df.columns else batt_col,
                "p_out_col": p_out_col,
                "p_loss_col": p_loss_col if p_loss_col in df.columns else "",
                "energy_in_kwh": e_in,
                "energy_out_kwh": e_out,
                "loss_energy_kwh": e_loss,
                "efficiency_percent": eta,
            }
        )

    # Charge: LVDC input -> battery side output
    if charge_mask.any():
        e_in = _integrate_conditional_power_kwh(df, p_out_col, dt_s, charge_mask, mode="negative")

        if batt_col in df.columns:
            e_out = _integrate_conditional_power_kwh(
                df, batt_col, dt_s, charge_mask, mode="negative"
            )
        else:
            e_out = _integrate_conditional_power_kwh(
                df, p_in_col, dt_s, charge_mask, mode="negative"
            )

        e_loss = _integrate_conditional_power_kwh(
            df, p_loss_col, dt_s, charge_mask, mode="positive"
        )

        if e_loss <= 1.0e-12 and e_in > 0.0 and e_out > 0.0:
            e_loss = max(0.0, e_in - e_out)

        eta = 100.0 * e_out / e_in if e_in > 1.0e-12 else 0.0

        rows.append(
            {
                "stage": "BESS DC/DC converter — charge",
                "p_in_col": f"{p_out_col} (negative; LVDC input)",
                "p_out_col": f"{batt_col} (negative; battery charging)"
                if batt_col in df.columns
                else p_in_col,
                "p_loss_col": p_loss_col if p_loss_col in df.columns else "",
                "energy_in_kwh": e_in,
                "energy_out_kwh": e_out,
                "loss_energy_kwh": e_loss,
                "efficiency_percent": eta,
            }
        )

    return rows


def _build_power_flow_report(
    df: pd.DataFrame, summary: dict[str, Any], report_dir: Path
) -> pd.DataFrame:
    dt_s = float(summary.get("dt", 0.0))

    rows: list[dict[str, Any]] = []

    stage_defs = [
        {
            "stage": "Genset electrical conversion",
            "p_in": ["unit.genset1.p_internal_w"],
            "p_out": ["unit.genset1.p_out_w"],
            "p_loss": ["unit.genset1.p_stator_loss_w", "unit.genset1.p_loss_w"],
        },
        {
            "stage": "Transformer",
            "p_in": ["unit.tr1.p_in_w"],
            "p_out": ["unit.tr1.p_out_w"],
            "p_loss": ["unit.tr1.p_loss_w"],
        },
        {
            "stage": "AFE MVAC-MVDC",
            "p_in": ["unit.afe1.p_in_w"],
            "p_out": ["unit.afe1.p_out_w"],
            "p_loss": ["unit.afe1.p_loss_w"],
        },
        {
            "stage": "LVDC-LVAC inverter",
            "p_in": ["unit.inv1.p_dc_in_w", "unit.inv1.p_in_w"],
            "p_out": ["unit.inv1.p_ac_out_w", "unit.inv1.p_out_w"],
            "p_loss": ["unit.inv1.p_loss_w"],
        },
    ]

    for s in stage_defs:
        p_in_col = _first_existing_col(df, s["p_in"])
        p_out_col = _first_existing_col(df, s["p_out"])
        p_loss_col = _first_existing_col(df, s["p_loss"])

        if p_in_col is None and p_out_col is None and p_loss_col is None:
            continue

        rows.append(
            _stage_energy_row(
                df=df,
                dt_s=dt_s,
                stage=s["stage"],
                p_in_col=p_in_col,
                p_out_col=p_out_col,
                p_loss_col=p_loss_col,
            )
        )
    rows.extend(_build_bess_dc_dc_power_flow_rows(df, dt_s))

    # DAB special handling: current DAB outputs often use signed port powers.
    dab_loss_col = _first_existing_col(df, ["unit.dab1.p_loss_w"])
    if "unit.dab1.p_mv_w" in df.columns and "unit.dab1.p_lv_w" in df.columns:
        rows.insert(
            3,
            _bidirectional_two_port_row(
                df=df,
                dt_s=dt_s,
                stage="DAB MVDC-LVDC",
                port_a_col="unit.dab1.p_mv_w",
                port_b_col="unit.dab1.p_lv_w",
                p_loss_col=dab_loss_col,
            ),
        )
    else:
        dab_p_in_col = _first_existing_col(df, ["unit.dab1.p_in_w"])
        dab_p_out_col = _first_existing_col(df, ["unit.dab1.p_out_w"])
        if dab_p_in_col is not None or dab_p_out_col is not None or dab_loss_col is not None:
            rows.insert(
                3,
                _stage_energy_row(
                    df=df,
                    dt_s=dt_s,
                    stage="DAB MVDC-LVDC",
                    p_in_col=dab_p_in_col,
                    p_out_col=dab_p_out_col,
                    p_loss_col=dab_loss_col,
                ),
            )

    pf = pd.DataFrame(rows)

    if not pf.empty:
        pf.to_csv(report_dir / "power_flow_report.csv", index=False)

        lines: list[str] = []
        lines.append("# Power-Flow Report")
        lines.append("")
        lines.append(
            "This report integrates the time-series power traces into stage energy flows. "
            "For signed bidirectional ports, energy input is calculated from negative port "
            "power and energy output from positive port power, making the report valid for "
            "both forward and reverse flow."
        )
        lines.append("")
        lines.append("| Stage | Energy in [kWh] | Energy out [kWh] | Loss [kWh] | Efficiency [%] |")
        lines.append("|---|---:|---:|---:|---:|")

        for _, r in pf.iterrows():
            lines.append(
                f"| {r['stage']} | "
                f"{r['energy_in_kwh']:.6f} | "
                f"{r['energy_out_kwh']:.6f} | "
                f"{r['loss_energy_kwh']:.6f} | "
                f"{r['efficiency_percent']:.3f} |"
            )

        lines.append("")
        lines.append("## Traceability")
        lines.append("")
        lines.append("| Stage | Input column(s) | Output column(s) | Loss column |")
        lines.append("|---|---|---|---|")
        for _, r in pf.iterrows():
            lines.append(
                f"| {r['stage']} | `{r['p_in_col']}` | `{r['p_out_col']}` | `{r['p_loss_col']}` |"
            )

        (report_dir / "power_flow_report.md").write_text("\n".join(lines), encoding="utf-8")

    return pf


# ---------------------------------------------------------------------------
# Event log
# ---------------------------------------------------------------------------


def _extract_intervals(
    df: pd.DataFrame,
    col: str,
    *,
    threshold: float = 0.5,
    dt_s: float = 0.0,
) -> list[tuple[float, float, float]]:
    if col not in df.columns or "t_s" not in df.columns:
        return []

    values = _to_numeric(df, col)
    times = _to_numeric(df, "t_s")

    active = values > threshold
    intervals: list[tuple[float, float, float]] = []

    start_t: float | None = None
    max_val = 0.0
    last_t = 0.0

    for t, is_active, val in zip(times, active, values):
        t = float(t)
        val = float(val)

        if is_active and start_t is None:
            start_t = t
            max_val = val

        if is_active:
            max_val = max(max_val, val)

        if not is_active and start_t is not None:
            end_t = last_t + dt_s
            intervals.append((start_t, end_t, max_val))
            start_t = None
            max_val = 0.0

        last_t = t

    if start_t is not None:
        intervals.append((start_t, last_t + dt_s, max_val))

    return intervals


def _build_event_log(df: pd.DataFrame, summary: dict[str, Any], report_dir: Path) -> pd.DataFrame:
    dt_s = float(summary.get("dt", 0.0))
    rows: list[dict[str, Any]] = []

    # Functional voltage-ownership status events.
    for col in df.columns:
        if col.startswith("control.bus.") and col.endswith(".voltage_owner_ok"):
            if _to_numeric(df, col).max() <= 0.5:
                continue
            parts = col.split(".")
            bus_name = parts[2] if len(parts) >= 4 else ""
            vref_col = f"control.bus.{bus_name}.v_ref_pu"
            vref = float(_to_numeric(df, vref_col).iloc[0]) if vref_col in df.columns else 0.0
            start_s = float(_to_numeric(df, "t_s").iloc[0])
            end_s = float(_to_numeric(df, "t_s").iloc[-1] + dt_s)
            rows.append(
                {
                    "start_s": start_s,
                    "end_s": end_s,
                    "duration_s": max(0.0, end_s - start_s),
                    "event": "voltage_ownership",
                    "component": bus_name,
                    "detail": f"Functional voltage ownership active, v_ref={vref:.4f} pu",
                    "max_value": vref,
                    "unit": "pu",
                }
            )

    # Bus residual / unserved events.
    bus_names = summary.get("buses", [])
    for bus in bus_names:
        col = f"bus.{bus}.unserved_power_w"
        if col in df.columns:
            intervals = _extract_intervals(df, col, threshold=1.0, dt_s=dt_s)
            for start, end, _ in intervals:
                subset = df[(df["t_s"] >= start) & (df["t_s"] < end)]
                max_unserved = float(_to_numeric(subset, col).max()) if not subset.empty else 0.0
                rows.append(
                    {
                        "start_s": start,
                        "end_s": end,
                        "duration_s": max(0.0, end - start),
                        "event": "unserved_power",
                        "component": bus,
                        "detail": f"Unserved power on bus {bus}",
                        "max_value": max_unserved,
                        "unit": "W",
                    }
                )

    # Limit/constraint flag events.
    suffixes = (
        "current_limit_hit",
        "ac_current_limit_hit",
        "dc_current_limit_hit",
        "in_current_limit_hit",
        "out_current_limit_hit",
        "srating_limit_hit",
        "delta_limit_hit",
        "output_clipped",
        "discharge_current_limit_hit",
        "charge_current_limit_hit",
    )

    flag_cols = [
        c for c in df.columns if c.startswith("unit.") and any(c.endswith(s) for s in suffixes)
    ]

    for col in flag_cols:
        if _to_numeric(df, col).max() <= 0.5:
            continue

        intervals = _extract_intervals(df, col, threshold=0.5, dt_s=dt_s)
        parts = col.split(".")
        unit_name = parts[1] if len(parts) > 1 else ""

        for start, end, max_val in intervals:
            rows.append(
                {
                    "start_s": start,
                    "end_s": end,
                    "duration_s": max(0.0, end - start),
                    "event": "constraint_flag",
                    "component": unit_name,
                    "detail": col,
                    "max_value": max_val,
                    "unit": "-",
                }
            )

    # BESS charge/discharge intervals.
    bess_col = "unit.lvdc_ess_conv.p_out_w"
    if bess_col in df.columns:
        p = _to_numeric(df, bess_col)

        df_tmp = df.copy()
        df_tmp["__bess_discharge"] = (p > 1.0).astype(float)
        df_tmp["__bess_charge"] = (p < -1.0).astype(float)

        for start, end, _ in _extract_intervals(
            df_tmp, "__bess_discharge", threshold=0.5, dt_s=dt_s
        ):
            subset = df[(df["t_s"] >= start) & (df["t_s"] < end)]
            max_p = float(_to_numeric(subset, bess_col).max()) if not subset.empty else 0.0
            rows.append(
                {
                    "start_s": start,
                    "end_s": end,
                    "duration_s": max(0.0, end - start),
                    "event": "bess_discharge",
                    "component": "lvdc_ess_conv",
                    "detail": "BESS converter discharging to LVDC bus",
                    "max_value": max_p,
                    "unit": "W",
                }
            )

        for start, end, _ in _extract_intervals(df_tmp, "__bess_charge", threshold=0.5, dt_s=dt_s):
            subset = df[(df["t_s"] >= start) & (df["t_s"] < end)]
            min_p = float(_to_numeric(subset, bess_col).min()) if not subset.empty else 0.0
            rows.append(
                {
                    "start_s": start,
                    "end_s": end,
                    "duration_s": max(0.0, end - start),
                    "event": "bess_charge",
                    "component": "lvdc_ess_conv",
                    "detail": "BESS converter charging from LVDC bus",
                    "max_value": min_p,
                    "unit": "W",
                }
            )

    events = pd.DataFrame(rows)

    event_cols = [
        "start_s",
        "end_s",
        "duration_s",
        "event",
        "component",
        "detail",
        "max_value",
        "unit",
    ]

    if events.empty:
        events = pd.DataFrame(columns=event_cols)
        events.to_csv(report_dir / "event_log.csv", index=False)
        (report_dir / "event_log.md").write_text(
            "# Event Log\n\nNo events detected for this run.\n",
            encoding="utf-8",
        )
        return events

    events = events.sort_values(["start_s", "event", "component"]).reset_index(drop=True)
    events.to_csv(report_dir / "event_log.csv", index=False)

    lines: list[str] = []
    lines.append("# Event Log")
    lines.append("")
    lines.append(
        "The event log extracts readable intervals from the time-series flags and diagnostics. "
        "It is intended for validation review, not for replacing the raw CSV trace."
    )
    lines.append("")
    lines.append(
        "| Start [s] | End [s] | Duration [s] | Event | Component | Detail | Max value | Unit |"
    )
    lines.append("|---:|---:|---:|---|---|---|---:|---|")

    for _, r in events.iterrows():
        lines.append(
            f"| {r['start_s']:.3f} | "
            f"{r['end_s']:.3f} | "
            f"{r['duration_s']:.3f} | "
            f"{r['event']} | "
            f"{r['component']} | "
            f"{r['detail']} | "
            f"{r['max_value']:.3f} | "
            f"{r['unit']} |"
        )

    (report_dir / "event_log.md").write_text("\n".join(lines), encoding="utf-8")
    return events


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------


def _plot_lines(
    df: pd.DataFrame,
    columns: list[str],
    title: str,
    ylabel: str,
    out_path: Path,
    scale: float = 1.0,
) -> None:
    available = [c for c in columns if c in df.columns]
    if not available:
        return

    fig, ax = plt.subplots(figsize=(10, 5))
    for col in available:
        ax.plot(df["t_s"], _to_numeric(df, col) * scale, label=col)

    ax.set_title(title)
    ax.set_xlabel("Time [s]")
    ax.set_ylabel(ylabel)
    ax.grid(True)
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def _plot_bus_residuals(df: pd.DataFrame, out_path: Path) -> None:
    cols = [c for c in df.columns if c.startswith("bus.") and c.endswith(".p_residual_w")]
    _plot_lines(
        df=df,
        columns=cols,
        title="Bus active-power residuals",
        ylabel="Residual power [kW]",
        out_path=out_path,
        scale=1.0 / 1000.0,
    )


def _plot_system_unserved(df: pd.DataFrame, out_path: Path) -> None:
    cols = [
        "system.unserved_power_w",
        "system.surplus_power_w",
        "system.max_abs_bus_residual_w",
    ]
    _plot_lines(
        df=df,
        columns=cols,
        title="System residual and unserved-load diagnostics",
        ylabel="Power [kW]",
        out_path=out_path,
        scale=1.0 / 1000.0,
    )


def _plot_load_and_supply(df: pd.DataFrame, out_path: Path) -> None:
    load_cols = _load_power_cols(df)
    candidate_cols = []
    candidate_cols.extend(load_cols)
    candidate_cols.extend(
        [
            "unit.inv1.p_ac_out_w",
            "unit.afe1.p_out_w",
            "unit.genset1.p_out_w",
        ]
    )
    candidate_cols = list(dict.fromkeys([c for c in candidate_cols if c in df.columns]))

    if not candidate_cols:
        return

    fig, ax = plt.subplots(figsize=(10, 5))
    for col in candidate_cols:
        y = _to_numeric(df, col)
        if col in load_cols:
            # Loads are plotted as positive requested demand even if an older
            # run stored load p_w using the signed bus-injection convention.
            y = y.abs()
        ax.plot(df["t_s"], y / 1000.0, label=col)

    ax.set_title("Load demand and main supplied powers")
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Power [kW]")
    ax.grid(True)
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def _plot_bess(df: pd.DataFrame, out_path_power: Path, out_path_soc: Path) -> None:
    power_cols = [
        "unit.lvdc_ess_conv.p_out_w",
        "unit.lvdc_ess_conv.p_in_w",
        "unit.battery_pack.p_bus_w",
    ]
    _plot_lines(
        df=df,
        columns=power_cols,
        title="BESS branch power",
        ylabel="Power [kW]",
        out_path=out_path_power,
        scale=1.0 / 1000.0,
    )

    soc_cols = ["unit.battery_pack.soc"]
    _plot_lines(
        df=df,
        columns=soc_cols,
        title="Battery state of charge",
        ylabel="SoC [-]",
        out_path=out_path_soc,
        scale=1.0,
    )


def _plot_losses(df: pd.DataFrame, out_path: Path) -> None:
    common_cols = [
        "unit.inv1.p_loss_w",
        "unit.dab1.p_loss_w",
        "unit.afe1.p_loss_w",
        "unit.tr1.p_loss_w",
        "unit.genset1.p_stator_loss_w",
    ]
    cols = [c for c in common_cols if c in df.columns]
    for c in _loss_cols(df):
        if c not in cols:
            cols.append(c)
    _plot_lines(
        df=df,
        columns=cols,
        title="Component losses",
        ylabel="Loss [kW]",
        out_path=out_path,
        scale=1.0 / 1000.0,
    )


def _plot_bus_voltages(df: pd.DataFrame, out_path: Path) -> None:
    cols = [c for c in df.columns if c.startswith("bus.") and c.endswith(".v_pu")]
    _plot_lines(
        df=df,
        columns=cols,
        title="Bus voltage references / applied per-unit voltages",
        ylabel="Voltage [pu]",
        out_path=out_path,
        scale=1.0,
    )


def _plot_limit_flags(df: pd.DataFrame, out_path: Path) -> None:
    suffixes = (
        "current_limit_hit",
        "ac_current_limit_hit",
        "dc_current_limit_hit",
        "in_current_limit_hit",
        "out_current_limit_hit",
        "srating_limit_hit",
        "delta_limit_hit",
        "output_clipped",
        "discharge_current_limit_hit",
        "charge_current_limit_hit",
    )
    cols = [c for c in df.columns if c.startswith("unit.") and any(c.endswith(s) for s in suffixes)]
    if not cols:
        return

    fig, ax = plt.subplots(figsize=(10, 5))
    for col in cols:
        if _to_numeric(df, col).max() > 0:
            ax.plot(df["t_s"], _to_numeric(df, col), label=col)

    if not ax.lines:
        plt.close(fig)
        return

    ax.set_title("Active constraint / limit flags")
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Flag [-]")
    ax.grid(True)
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def _plot_stage_loss_breakdown(power_flow: pd.DataFrame, out_path: Path) -> None:
    if power_flow.empty or "loss_energy_kwh" not in power_flow.columns:
        return

    pf = power_flow.copy()
    pf = pf[pf["loss_energy_kwh"] > 0.0]

    if pf.empty:
        return

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(pf["stage"], pf["loss_energy_kwh"])
    ax.set_title("Stage-by-stage loss energy")
    ax.set_xlabel("Stage")
    ax.set_ylabel("Loss energy [kWh]")
    ax.grid(True, axis="y")
    ax.tick_params(axis="x", rotation=30)
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def _plot_cumulative_fuel_co2(df: pd.DataFrame, summary: dict[str, Any], out_path: Path) -> None:
    dt_s = float(summary.get("dt", 0.0))

    fuel_cols = [c for c in df.columns if c.startswith("unit.") and c.endswith(".fuel_flow_kg_s")]
    co2_cols = [c for c in df.columns if c.startswith("unit.") and c.endswith(".co2_flow_kg_s")]

    if not fuel_cols and not co2_cols:
        return

    fuel = pd.Series([0.0] * len(df), index=df.index)
    co2 = pd.Series([0.0] * len(df), index=df.index)

    for c in fuel_cols:
        fuel = fuel + _to_numeric(df, c).clip(lower=0.0)
    for c in co2_cols:
        co2 = co2 + _to_numeric(df, c).clip(lower=0.0)

    fuel_cum = fuel.cumsum() * dt_s
    co2_cum = co2.cumsum() * dt_s

    fig, ax = plt.subplots(figsize=(10, 5))
    if fuel_cols:
        ax.plot(df["t_s"], fuel_cum, label="cumulative fuel [kg]")
    if co2_cols:
        ax.plot(df["t_s"], co2_cum, label="cumulative CO2 [kg]")

    ax.set_title("Cumulative fuel and emissions")
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Mass [kg]")
    ax.grid(True)
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def _plot_energy_summary_bar(extended: dict[str, float], out_path: Path) -> None:
    items = [
        ("Requested load", extended.get("total_requested_load_energy_kwh", 0.0)),
        ("Served load", extended.get("estimated_served_load_energy_kwh", 0.0)),
        ("Genset output", extended.get("total_genset_electric_energy_kwh", 0.0)),
        ("BESS discharge", extended.get("bess_converter_discharge_energy_kwh", 0.0)),
        ("Logged losses", extended.get("total_logged_loss_energy_kwh", 0.0)),
    ]

    items = [(name, val) for name, val in items if abs(val) > 1.0e-12]
    if not items:
        return

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar([x[0] for x in items], [x[1] for x in items])
    ax.set_title("Energy summary")
    ax.set_xlabel("Quantity")
    ax.set_ylabel("Energy [kWh]")
    ax.grid(True, axis="y")
    ax.tick_params(axis="x", rotation=20)
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Markdown reports
# ---------------------------------------------------------------------------


def _write_kpi_report(summary: dict[str, Any], report_dir: Path, plot_files: list[Path]) -> None:
    kpis = summary.get("kpis", {})
    bus_kpis = kpis.get("bus", {})
    extended = summary.get("extended_kpis", {})
    status, status_details = _run_status(summary)

    lines: list[str] = []
    lines.append("# mcpowersimpy Run Report")
    lines.append("")
    lines.append(
        "This report summarizes one mcpowersimpy run for system-level evaluation of "
        "power routing, conversion losses, storage contribution, fuel use, emissions, "
        "and constraint compliance."
    )
    lines.append("")
    lines.append("## Run overview")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    lines.append(f"| Scenario | `{summary.get('scenario', 'unknown')}` |")
    lines.append(f"| Steps | `{summary.get('steps', 'unknown')}` |")
    lines.append(f"| Time step [s] | `{summary.get('dt', 'unknown')}` |")
    lines.append(f"| Seed | `{summary.get('seed', 'unknown')}` |")
    lines.append(f"| Run status | **{status}** |")
    lines.append(f"| Status detail | {', '.join(status_details)} |")
    lines.append("")
    lines.append("## Energy, fuel, and emissions summary")
    lines.append("")
    lines.append("| KPI | Value |")
    lines.append("|---|---:|")
    lines.append(
        f"| Requested load energy [kWh] | "
        f"{_format_float(extended.get('total_requested_load_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Estimated served-load energy [kWh] | "
        f"{_format_float(extended.get('estimated_served_load_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Total electrical source output energy [kWh] | "
        f"{_format_float(extended.get('total_electrical_source_output_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Genset electrical output energy [kWh] | "
        f"{_format_float(extended.get('total_genset_electric_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Fuel-cell electrical output energy [kWh] | "
        f"{_format_float(extended.get('total_fc_electric_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Total fuel consumed [kg] | {_format_float(extended.get('total_fuel_kg', 0.0), 6)} |"
    )
    lines.append(
        f"| Total hydrogen consumed [kg] | {_format_float(extended.get('total_h2_kg', 0.0), 6)} |"
    )
    lines.append(
        f"| Total CO2 emitted [kg] | {_format_float(extended.get('total_co2_kg', 0.0), 6)} |"
    )
    lines.append(
        f"| Specific fuel [g/kWh served load] | "
        f"{_format_float(extended.get('specific_fuel_g_per_kwh_served_load', 0.0), 3)} |"
    )
    lines.append(
        f"| Specific CO2 [g/kWh served load] | "
        f"{_format_float(extended.get('specific_co2_g_per_kwh_served_load', 0.0), 3)} |"
    )
    lines.append(
        f"| Estimated served-load / source-output efficiency [%] | "
        f"{_format_float(extended.get('estimated_served_load_to_source_efficiency_percent', 0.0), 3)} |"
    )
    lines.append(
        f"| Requested load / genset-output ratio [%] | "
        f"{_format_float(extended.get('requested_load_to_genset_output_ratio_percent', 0.0), 3)} |"
    )
    lines.append("")
    lines.append(
        "Note: the requested-load/genset-output ratio is a diagnostic ratio, not a physical "
        "efficiency. The served-load/source-output efficiency is the preferred efficiency KPI, "
        "especially when unserved load is present."
    )
    lines.append("")
    lines.append("## Power-flow and conversion-loss summary")
    lines.append("")
    lines.append("| KPI | Value |")
    lines.append("|---|---:|")
    lines.append(
        f"| Logged component loss energy [kWh] | "
        f"{_format_float(extended.get('total_logged_loss_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Logged loss share of electrical source output [%] | "
        f"{_format_float(extended.get('logged_loss_share_percent', 0.0), 3)} |"
    )
    lines.append("")
    if (report_dir / "power_flow_report.md").exists():
        lines.append("Detailed stage-by-stage energy flow is available in `power_flow_report.md`.")
    lines.append("")
    lines.append("## Storage contribution")
    lines.append("")
    lines.append("| KPI | Value |")
    lines.append("|---|---:|")
    lines.append(
        f"| BESS converter discharge energy [kWh] | "
        f"{_format_float(extended.get('bess_converter_discharge_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| BESS converter charge energy [kWh] | "
        f"{_format_float(extended.get('bess_converter_charge_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Battery discharge energy [kWh] | "
        f"{_format_float(extended.get('battery_discharge_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Battery charge energy [kWh] | "
        f"{_format_float(extended.get('battery_charge_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Battery throughput energy [kWh] | "
        f"{_format_float(extended.get('battery_throughput_energy_kwh', 0.0), 6)} |"
    )
    lines.append("")
    lines.append("## Constraint and validation diagnostics")
    lines.append("")
    lines.append("| KPI | Value |")
    lines.append("|---|---:|")
    lines.append(
        f"| Total unserved energy [kWh] | {_format_float(kpis.get('total_unserved_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Total surplus energy [kWh] | {_format_float(kpis.get('total_surplus_energy_kwh', 0.0), 6)} |"
    )
    lines.append(
        f"| Max unserved power [kW] | {_format_float(kpis.get('max_unserved_power_w', 0.0) / 1000.0, 3)} |"
    )
    lines.append(
        f"| Max surplus power [kW] | {_format_float(kpis.get('max_surplus_power_w', 0.0) / 1000.0, 3)} |"
    )
    lines.append(
        f"| Max absolute bus residual [kW] | {_format_float(kpis.get('max_abs_bus_residual_w', 0.0) / 1000.0, 3)} |"
    )
    lines.append(
        f"| Unserved duration [s] | {_format_float(kpis.get('unserved_duration_s', 0.0), 3)} |"
    )
    lines.append(
        f"| Residual violation duration [s] | {_format_float(kpis.get('residual_violation_duration_s', 0.0), 3)} |"
    )
    lines.append(
        f"| Constraint flag duration [s] | {_format_float(kpis.get('constraint_flag_duration_s', 0.0), 3)} |"
    )
    lines.append("")
    lines.append("### Bus-level residual KPIs")
    lines.append("")
    lines.append(
        "| Bus | Unserved energy [kWh] | Max unserved [kW] | Residual violation [s] | Max abs residual [kW] |"
    )
    lines.append("|---|---:|---:|---:|---:|")

    for bus, bk in bus_kpis.items():
        lines.append(
            "| "
            f"{bus} | "
            f"{_format_float(bk.get('unserved_energy_kwh', 0.0), 6)} | "
            f"{_format_float(bk.get('max_unserved_power_w', 0.0) / 1000.0, 3)} | "
            f"{_format_float(bk.get('residual_violation_duration_s', 0.0), 3)} | "
            f"{_format_float(bk.get('max_abs_residual_w', 0.0) / 1000.0, 3)} |"
        )

    lines.append("")
    lines.append("## Generated plots")
    lines.append("")

    for p in plot_files:
        try:
            rel = p.relative_to(report_dir).as_posix()
        except ValueError:
            rel = p.as_posix()
        lines.append(f"- `{rel}`")

    lines.append("")
    lines.append("## Additional reports")
    lines.append("")
    if (report_dir / "power_flow_report.md").exists():
        lines.append("- `power_flow_report.md`")
    if (report_dir / "event_log.md").exists():
        lines.append("- `event_log.md`")

    provenance = summary.get("provenance", [])
    if provenance:
        lines.append("")
        lines.append("## Provenance")
        lines.append("")
        lines.append("| Kind | Path | SHA256 |")
        lines.append("|---|---|---|")
        for item in provenance:
            lines.append(
                f"| {item.get('kind', '')} | `{item.get('path', '')}` | `{item.get('sha256', '')}` |"
            )

    (report_dir / "kpi_report.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Main report generation
# ---------------------------------------------------------------------------


def generate_report(output_dir: Path) -> None:
    output_dir = output_dir.resolve()
    v1 = _read_v1_run(output_dir)
    if v1 is not None:
        df, summary = v1
    else:
        ts_path = output_dir / "timeseries.csv"
        if not ts_path.exists():
            raise FileNotFoundError(f"Could not find run.json or timeseries.csv in {output_dir}")
        df = pd.read_csv(ts_path)
        summary = _read_summary(output_dir / "summary.json")
    if "t_s" not in df.columns:
        raise ValueError("the time series must contain column 't_s'")

    summary["extended_kpis"] = _compute_extended_energy_kpis(df, summary)

    report_dir = output_dir / "report"
    plots_dir = report_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    plot_files: list[Path] = []

    jobs = [
        ("load_and_supply.png", lambda p: _plot_load_and_supply(df, p)),
        ("bess_power.png", lambda p: _plot_bess(df, p, plots_dir / "battery_soc.png")),
        ("losses.png", lambda p: _plot_losses(df, p)),
        ("bus_residuals.png", lambda p: _plot_bus_residuals(df, p)),
        ("system_unserved.png", lambda p: _plot_system_unserved(df, p)),
        ("bus_voltages.png", lambda p: _plot_bus_voltages(df, p)),
        ("limit_flags.png", lambda p: _plot_limit_flags(df, p)),
        ("cumulative_fuel_co2.png", lambda p: _plot_cumulative_fuel_co2(df, summary, p)),
        ("energy_summary.png", lambda p: _plot_energy_summary_bar(summary["extended_kpis"], p)),
    ]

    for filename, fn in jobs:
        out_path = plots_dir / filename
        fn(out_path)
        if out_path.exists() and out_path not in plot_files:
            plot_files.append(out_path)

    soc_path = plots_dir / "battery_soc.png"
    if soc_path.exists() and soc_path not in plot_files:
        plot_files.append(soc_path)

    power_flow = _build_power_flow_report(df=df, summary=summary, report_dir=report_dir)
    _build_event_log(df=df, summary=summary, report_dir=report_dir)

    stage_loss_path = plots_dir / "stage_loss_breakdown.png"
    _plot_stage_loss_breakdown(power_flow, stage_loss_path)
    if stage_loss_path.exists() and stage_loss_path not in plot_files:
        plot_files.append(stage_loss_path)

    _write_kpi_report(summary=summary, report_dir=report_dir, plot_files=plot_files)

    print(f"Report written to: {report_dir}")
    print(f"KPI report: {report_dir / 'kpi_report.md'}")
    print(f"Power-flow report: {report_dir / 'power_flow_report.md'}")
    print(f"Event log: {report_dir / 'event_log.md'}")
    print(f"Plots: {plots_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate mcpowersimpy plots and KPI report.")
    parser.add_argument(
        "output_dir",
        type=Path,
        help="Run output directory: run.json with timeseries.parquet or .csv (v1 engine), "
        "or timeseries.csv and summary.json (output folders of the former v0.1 engine)",
    )
    args = parser.parse_args()
    generate_report(args.output_dir)


if __name__ == "__main__":
    main()
