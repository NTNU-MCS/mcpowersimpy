"""Fit evidence of the loss models (D4.2 Ch. 8 item 4) and the dt-study record (item 5).

Fit evidence (``@generic/efficiency/fit_evidence.json`` in the package, written by
``tools/fit_loss.py``):
per efficiency data file the dataset, its source, the kind (``published`` or ``synthetic``),
whether the curve is on its own per-unit base (``per_unit``: scaled to the unit rating with
``rating_w``), the error of the table model (linear interpolation, the model the units use with
``pwl_csv_1d``) and of the quadratic fit at the supplied points, and the uses in which the curve is
a proxy (``proxy``: unit type, or ``drive_chain`` for the stages of a load's drive chain); per
coefficient set (``quadratic_loss_pu`` of a unit, for example the generator loss) the fitted
values and their error. Case packs supply their own evidence file with the same schema.

Item 4 classifies each loss-model source of a unit:

| Source | Verdict |
|---|---|
| published data, model within +-0.3 % absolute at the supplied points | PASS (flag ``scaled`` for a per-unit curve) |
| published data, model outside the tolerance | FAIL |
| proxy in this use | N/A: proxy, no supplier data (flag ``proxy``) |
| synthetic data | N/A: synthetic, no supplier data |
| no evidence (constant efficiency, hand-set coefficients, other files) | N/A: no fit evidence |

dt-study record (``@mcpowersimpy/verification/dt_study.json`` in the package, written by
``tools/dt_study.py``): per
scenario (path and SHA-256 of the scenario chain) the metrics at each dt and the verdict against
the bounds of the study.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Iterable
from pathlib import Path
from typing import Any

EVIDENCE_SCHEMA = 1
DT_SCHEMA = 1
ETA_TOL_ABS = 0.003  # D4.2 Ch. 8: +-0.3 % absolute at the supplied points
COEF_RTOL = 1.0e-6

_AFE_PROXY = "diode-rectifier curve as AFE efficiency (no public MV AFE curve)"
_DRIVE_PROXY = "Ghimire inverter and motor chain applied outside its class (MW-class drives)"
_GHIMIRE = "Ghimire et al. 2022, Table VIII, sampled 5-100 % (scaled to 1 MW)"
_CHEN = "Chen et al. 2023, Fig. 18 (digitised; 200 kW prototype), split per direction"
_SYN = "synthetic, author-defined from common criteria for this component"

# Annotations of the generic datasets (by fit-report dataset name).
NOTES: dict[str, dict[str, Any]] = {
    "ghimire2022_generator": {"kind": "published", "per_unit": True},
    "ghimire2022_motor": {
        "kind": "published",
        "per_unit": True,
        "proxy": {"drive_chain": _DRIVE_PROXY},
    },
    "ghimire2022_buck_charging": {"kind": "published", "per_unit": True},
    "ghimire2022_boost_discharging": {"kind": "published", "per_unit": True},
    "ghimire2022_inverter": {
        "kind": "published",
        "per_unit": True,
        "proxy": {"drive_chain": _DRIVE_PROXY},
    },
    "ghimire2022_diode_rectifier": {
        "kind": "published",
        "per_unit": True,
        "proxy": {"AFEMvacMvdcConverter": _AFE_PROXY},
    },
    "dab_chen2023_forward_mv_to_lv": {"kind": "published"},
    "dab_chen2023_reverse_lv_to_mv": {"kind": "published"},
    "dab_chen2023_forward_pu": {"kind": "published", "per_unit": True},
    "dab_chen2023_reverse_pu": {"kind": "published", "per_unit": True},
}
COEFFICIENT_FILE = "data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv"


def evidence_datasets() -> list[Any]:
    """Datasets of the evidence: the fit-report datasets plus the files the units read that the
    report does not list (the per-direction Chen tables)."""
    from mcpowersimpy.reporting.fit_report import Dataset, generic_datasets

    extra = [
        Dataset(
            f"dab_chen2023_{d}_pu",
            f"data/generic/converters/dab_chen2023_{d}_pu.csv",
            "load_pu",
            x_scale=1e6,
            source=_CHEN,
        )
        for d in ("forward", "reverse")
    ]
    return [*generic_datasets(), *extra]


def build_fit_evidence(
    root: Path,
    datasets: list[Any] | None = None,
    notes: dict[str, dict[str, Any]] | None = None,
    coefficient_file: str | None = COEFFICIENT_FILE,
) -> dict[str, Any]:
    """Fit evidence (deterministic; written by ``tools/fit_loss.py``). Dataset files are relative
    to ``root``. Default: the generic data with ``NOTES`` (``root``: the package's
    ``data_root("mcpowersimpy")``, which holds ``data/generic``); a case pack passes its root, its
    datasets (manifest) and annotations (``kind``, ``per_unit``, ``proxy`` per dataset name) and
    no coefficient file."""
    from mcpowersimpy.io.run_record import text_sha256
    from mcpowersimpy.reporting.fit_report import fit_dataset

    notes = NOTES if notes is None else notes
    files = []
    for ds in evidence_datasets() if datasets is None else datasets:
        f = fit_dataset(ds, root)
        note = notes.get(ds.name, {})
        files.append(
            {
                "dataset": ds.name,
                "file": ds.file,
                "sha256": text_sha256(root / ds.file),
                "row_filter": ds.row_filter or None,
                "source": ds.source,
                "kind": note.get("kind", "published"),
                "per_unit": bool(note.get("per_unit", False)),
                "points": int(len(f.x)),
                "table_max_abs_error": round(float(f.table_max_abs_error), 12),
                "quadratic_max_abs_error": round(float(f.fit.max_abs_error), 12),
                "model_of_record": f.model_of_record,
                "record_max_abs_error": round(float(f.record_max_abs_error), 12),
                "proxy": note.get("proxy", {}),
            }
        )
    coefficients = []
    rows = []
    if coefficient_file is not None:
        with (root / coefficient_file).open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    if rows:
        for r in rows:
            name = f"ghimire2022_{r['component']}"
            err = max(
                float(r["max_abs_error_pct_5pct_grid"]), float(r["max_abs_error_pct_1pct_grid"])
            )
            coefficients.append(
                {
                    "dataset": name,
                    "type": "quadratic_loss_pu",
                    "a0_pu": float(r["a0_pu"]),
                    "a1": float(r["a1"]),
                    "a2_pu": float(r["a2_pu"]),
                    "source": f"{COEFFICIENT_FILE} ({_GHIMIRE})",
                    "kind": "published",
                    "max_abs_error": round(err / 100.0, 12),
                    "proxy": NOTES.get(name, {}).get("proxy", {}),
                }
            )
    return {
        "schema": EVIDENCE_SCHEMA,
        "target_abs": ETA_TOL_ABS,
        "note": "generated by tools/fit_loss.py; errors in absolute efficiency (fraction)",
        "files": files,
        "coefficients": coefficients,
    }


def dump(obj: dict[str, Any]) -> str:
    return json.dumps(obj, indent=1, sort_keys=False) + "\n"


def load_evidence(paths: Iterable[Path | str]) -> dict[str, Any]:
    """Merge evidence files; later files add entries.

    The same file listed twice is read once. An entry for the same data file (same ``file`` path
    or the same SHA-256) or the same coefficient set in two different evidence files is an error
    (a case pack's evidence adds to the generic evidence and never overrides it); entries of one
    file may share a data file (datasets with row filters)."""
    out: dict[str, Any] = {"files": [], "coefficients": []}
    seen_paths: set[Path] = set()
    owner_file: dict[str, Path] = {}
    owner_coef: list[tuple[dict[str, Any], Path]] = []
    for p in paths:
        path = Path(p).resolve()
        if path in seen_paths:
            continue
        seen_paths.add(path)
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("schema") != EVIDENCE_SCHEMA:
            raise ValueError(f"{p}: fit evidence schema {d.get('schema')} (expected 1)")
        for e in d.get("files", []):
            for key in (f"file:{_norm(e['file'])}", f"sha:{e.get('sha256')}"):
                if key == "sha:None":
                    continue
                other = owner_file.get(key)
                if other is not None and other != path:
                    raise ValueError(
                        f"fit evidence for '{e['file']}' ({e.get('dataset')}) is given in both "
                        f"{other} and {path}; an evidence file adds entries and never overrides"
                    )
                owner_file[key] = path
        for c in d.get("coefficients", []):
            for prev, other in owner_coef:
                if other != path and all(
                    math.isclose(float(c[k]), float(prev[k]), rel_tol=COEF_RTOL, abs_tol=1e-15)
                    for k in ("a0_pu", "a1", "a2_pu")
                ):
                    raise ValueError(
                        f"fit evidence for the coefficient set {c.get('dataset')} is given in "
                        f"both {other} and {path}"
                    )
            owner_coef.append((c, path))
        out["files"] += d.get("files", [])
        out["coefficients"] += d.get("coefficients", [])
    return out


def default_evidence_paths() -> list[Path]:
    from mcpowersimpy.core.resources import data_root

    p = data_root("generic") / "efficiency" / "fit_evidence.json"
    return [p] if p.exists() else []


# -- item 4 -------------------------------------------------------------------------------------


def _norm(path: str) -> str:
    return path.replace("\\", "/")


def _find_file(evidence: dict[str, Any], path: str, sha: str | None) -> dict[str, Any] | None:
    p = _norm(path)
    hits = [e for e in evidence["files"] if p == e["file"] or p.endswith("/" + e["file"])]
    if not hits and sha:
        hits = [e for e in evidence["files"] if e.get("sha256") == sha]
    if not hits:
        return None
    # A file with several datasets (row filters) counts with its worst entry.
    return max(hits, key=lambda e: e["record_max_abs_error"])


def _find_coefficients(evidence: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any] | None:
    for e in evidence["coefficients"]:
        if all(
            math.isclose(float(spec.get(k, math.nan)), e[k], rel_tol=COEF_RTOL, abs_tol=1e-15)
            for k in ("a0_pu", "a1", "a2_pu")
        ):
            return e
    return None


def _classify(entry: dict[str, Any] | None, context: str, error_key: str) -> dict[str, Any]:
    if entry is None:
        return {"verdict": "N/A", "reason": "no fit evidence"}
    proxy = entry.get("proxy", {}).get(context)
    if proxy:
        return {"verdict": "N/A", "reason": f"proxy, no supplier data: {proxy}", "flags": ["proxy"]}
    if entry.get("kind") == "synthetic":
        return {"verdict": "N/A", "reason": "synthetic, no supplier data"}
    err = float(entry[error_key])
    flags = ["scaled"] if entry.get("per_unit") else []
    if err <= ETA_TOL_ABS + 1e-12:
        return {
            "verdict": "PASS",
            "reason": f"{entry['dataset']}: {100 * err:.3f} % <= 0.3 %",
            "flags": flags,
        }
    return {
        "verdict": "FAIL",
        "reason": f"{entry['dataset']}: {100 * err:.3f} % > 0.3 %",
        "flags": flags,
    }


def _walk_specs(x: Any) -> Iterable[dict[str, Any]]:
    if isinstance(x, dict):
        if x.get("type") == "quadratic_loss_pu":
            yield x
        for v in x.values():
            yield from _walk_specs(v)
    elif isinstance(x, list):
        for v in x:
            yield from _walk_specs(v)


def loss_map_sources(
    scenario: Any,
    provenance: list[dict[str, Any]],
    unit_info: list[dict[str, Any]],
    evidence: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """Per unit with a loss model: the classified sources (item 4)."""
    info = {u["name"]: u for u in unit_info}
    out: dict[str, list[dict[str, Any]]] = {}
    for p in provenance:
        if p.get("kind") != "efficiency_curve":
            continue
        u = info.get(p["unit"])
        if u is None:
            continue
        context = "drive_chain" if u["category"] == "consumer" else u["type"]
        entry = _find_file(evidence, p["path"], p.get("sha256"))
        c = _classify(entry, context, "table_max_abs_error")
        c["source"] = _norm(p["path"])
        if c not in out.setdefault(p["unit"], []):
            out[p["unit"]].append(c)
    for spec_u in scenario.units:
        for spec in _walk_specs(spec_u.params or {}):
            c = _classify(_find_coefficients(evidence, spec), spec_u.type, "max_abs_error")
            c["source"] = "quadratic_loss_pu " + ", ".join(
                f"{k} {spec.get(k)}" for k in ("a0_pu", "a1", "a2_pu")
            )
            out.setdefault(spec_u.name, []).append(c)
    for u in unit_info:  # converters without an evidence-bearing source
        if u["category"] == "converter" and u["name"] not in out:
            why = (
                "loss parameters of a standard, not an efficiency curve"
                if u["type"] == "AcTransformer"
                else "no fit evidence (constant, table or hand-set loss model)"
            )
            out[u["name"]] = [{"verdict": "N/A", "reason": why, "source": "unit parameters"}]
    return out


# -- dt study (item 5) --------------------------------------------------------------------------


def default_dt_paths() -> list[Path]:
    from mcpowersimpy.core.resources import data_root

    p = data_root("mcpowersimpy") / "verification" / "dt_study.json"
    return [p] if p.exists() else []


def find_dt_record(paths: Iterable[Path | str], sha: str | None) -> dict[str, Any] | None:
    if not sha:
        return None
    for p in paths:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        for rec in d.get("scenarios", {}).values():
            if rec.get("sha256") == sha:
                return rec
    return None
