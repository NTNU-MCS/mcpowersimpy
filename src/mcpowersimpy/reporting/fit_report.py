"""Loss-fit report: quadratic loss fits of efficiency datasets against the D4.2 target of
+-0.3 % absolute at the supplied points (deviation No. 4, ``docs/modules/loss_models.md``).

For each dataset the quadratic fit (``core.efficiency.fit_quadratic_loss``) and the table model
(linear interpolation of the points) are evaluated at every point. The model of record is the
quadratic when it meets the target, else the table, which reproduces the points exactly.
``tools/fit_loss.py`` writes the report; ``generic_datasets()`` lists the generic data sets.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from mcpowersimpy.core.efficiency import ETA_FIT_TOL, LossFit, fit_quadratic_loss


@dataclass(frozen=True)
class Dataset:
    """Efficiency points of one curve: x in ``x_col`` times ``x_scale`` (W or A), eta in
    ``eta_col`` (fraction or percent)."""

    name: str
    file: str
    x_col: str
    eta_col: str = "eta"
    x_scale: float = 1.0
    quantity: str = "power"
    reference: str = "output"
    voltage_v: float | None = None
    source: str = ""
    row_filter: str = ""  # "column=value": keep matching rows only; x taken as |x|


@dataclass
class DatasetFit:
    dataset: Dataset
    x: np.ndarray
    eta: np.ndarray
    fit: LossFit
    table_max_abs_error: float
    notes: list[str] = field(default_factory=list)

    @property
    def model_of_record(self) -> str:
        return "quadratic" if self.fit.passes() else "table"

    @property
    def record_max_abs_error(self) -> float:
        return self.fit.max_abs_error if self.fit.passes() else self.table_max_abs_error

    def passes(self) -> bool:
        return self.record_max_abs_error <= ETA_FIT_TOL


def load_points(ds: Dataset, root: Path) -> tuple[np.ndarray, np.ndarray]:
    with (root / ds.file).open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if ds.row_filter:
        col, val = ds.row_filter.split("=", 1)
        rows = [r for r in rows if r[col] == val]
    x = np.array([abs(float(r[ds.x_col])) * ds.x_scale for r in rows])
    e = np.array([float(r[ds.eta_col]) for r in rows])
    e = np.where(e > 1.0, e * 0.01, e)
    order = np.argsort(x, kind="stable")
    return x[order], e[order]


def fit_dataset(ds: Dataset, root: Path) -> DatasetFit:
    x, e = load_points(ds, root)
    fit = fit_quadratic_loss(
        x, e, quantity=ds.quantity, reference=ds.reference, voltage_v=ds.voltage_v
    )
    pos = x > 0.0
    table = np.interp(x[pos], x, e)
    notes = []
    if not np.all(pos):
        notes.append(f"{int(np.sum(~pos))} point(s) at x <= 0 not fitted")
    return DatasetFit(ds, x, e, fit, float(np.max(np.abs(table - e[pos]))), notes)


def generic_datasets() -> list[Dataset]:
    """Efficiency curves in ``data/generic`` (all synthetic, see ``data/generic/SOURCES.md``)."""
    syn = "synthetic, author-defined from common criteria for this component"
    return (
        [
            Dataset(
                "afe", "data/generic/afe/eff_vs_power.csv", "power_kw", x_scale=1e3, source=syn
            ),
            Dataset(
                "dab",
                "data/generic/dab/eff_vs_power_generic.csv",
                "power_kw",
                x_scale=1e3,
                source=syn,
            ),
            Dataset(
                "lvdc_lvac_inverter",
                "data/generic/lvdc_lvac_inverter/eff_vs_power_generic.csv",
                "power_kw",
                x_scale=1e3,
                source=syn,
            ),
            Dataset(
                "bess_converter",
                "data/generic/bess_converter/eff_vs_power_generic.csv",
                "power_kw",
                x_scale=1e3,
                source=syn,
            ),
        ]
        + [
            Dataset(
                f"ghimire2022_{comp}",
                f"data/generic/{group}/ghimire2022_{comp}_eta_vs_load.csv",
                "load_pu",
                x_scale=1e6,
                source="Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW)",
            )
            for comp, group in (
                ("generator", "generator"),
                ("motor", "drive"),
                ("buck_charging", "bess_converter"),
                ("boost_discharging", "bess_converter"),
                ("inverter", "lvdc_lvac_inverter"),
                ("diode_rectifier", "rectifier"),
            )
        ]
        + [
            Dataset(
                f"dab_chen2023_{d}",
                "data/generic/converters/dab_chen2023_4kv1kv.csv",
                "power_kw",
                x_scale=1e3,
                row_filter=f"direction={d}",
                source="Chen et al. 2023, Fig. 18 (digitised; 200 kW prototype)",
            )
            for d in ("forward_mv_to_lv", "reverse_lv_to_mv")
        ]
    )


def datasets_from_manifest(entries: list[dict[str, Any]]) -> list[Dataset]:
    return [Dataset(**e) for e in entries]


def render_markdown(fits: list[DatasetFit], title: str, show_values: bool = True) -> str:
    """Report table. ``show_values=False`` reports pass or fail only (no fitted values)."""
    tol = ETA_FIT_TOL * 100.0
    lines = [
        f"# {title}",
        "",
        f"Target: efficiency within +-{tol:.1f} % absolute at every supplied point (D4.2 "
        "Ch. 8). Quadratic: P_loss = a0 + a1 x + a2 x^2, a_i >= 0, x in W or A at the "
        "reference port. Model of record: the quadratic if it meets the target, else the "
        "table (linear interpolation of the points).",
        "",
    ]
    if show_values:
        lines += [
            "| Dataset | Points | x | Reference | a0 (W) | a1 | a2 | Quadratic max abs "
            "error (%) | Quadratic | Model of record | Record max abs error (%) | Source |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for f in fits:
            d, q = f.dataset, f.fit
            lines.append(
                f"| {d.name} | {len(f.x)} | {d.quantity} | {d.reference} | {q.a0:.6g} | "
                f"{q.a1:.6g} | {q.a2:.6g} | {100 * q.max_abs_error:.3f} | "
                f"{'pass' if q.passes() else 'fail'} | {f.model_of_record} | "
                f"{100 * f.record_max_abs_error:.3f} | {d.source} |"
            )
    else:
        lines += [
            "| Dataset | Points | Quadratic | Model of record | Record within target |",
            "|---|---|---|---|---|",
        ]
        for f in fits:
            lines.append(
                f"| {f.dataset.name} | {len(f.x)} | "
                f"{'pass' if f.fit.passes() else 'fail'} | {f.model_of_record} | "
                f"{'yes' if f.passes() else 'no'} |"
            )
    notes = [(f.dataset.name, n) for f in fits for n in f.notes]
    if notes:
        lines += ["", "Notes:"] + [f"- {name}: {n}" for name, n in notes]
    return "\n".join(lines) + "\n"
