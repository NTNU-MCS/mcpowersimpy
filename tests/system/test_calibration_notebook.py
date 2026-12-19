"""The calibration notebook (``notebooks/calibration.ipynb``, D4.2 Conclusion "calibration
notebooks") runs without a Jupyter kernel: its code cells are executed in order in one namespace,
and its numbers equal the packaged fit evidence (``@generic/efficiency/fit_evidence.json``) and
the coefficient file it was written from. The notebook is not package data."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import matplotlib
import pytest
from helpers import REPO_ROOT

from mcpowersimpy.core.resources import data_root

NOTEBOOK = REPO_ROOT / "notebooks" / "calibration.ipynb"
EVIDENCE = data_root("generic") / "efficiency" / "fit_evidence.json"
TOL = 1e-9  # numpy releases differ in the last digits of a least-squares solution


def _code_cells() -> list[str]:
    nb = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    return ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]


@pytest.fixture(scope="module")
def ns() -> dict[str, Any]:
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    namespace: dict[str, Any] = {"__name__": "calibration_notebook"}
    for i, src in enumerate(_code_cells(), 1):
        exec(compile(src, f"{NOTEBOOK.name}, code cell {i}", "exec"), namespace)
    plt.close("all")
    return namespace


def test_cells_are_plain_python() -> None:
    """No IPython magics or shell escapes, so the cells run under plain Python."""
    for src in _code_cells():
        for line in src.splitlines():
            assert not line.lstrip().startswith(("%", "!")), line


def test_every_curve_equals_the_fit_evidence(ns: dict[str, Any]) -> None:
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    fits = ns["fits"]
    assert set(fits) == {e["dataset"] for e in evidence["files"]}
    for e in evidence["files"]:
        f = fits[e["dataset"]]
        assert len(f.x) == e["points"], e["dataset"]
        assert f.model_of_record == e["model_of_record"], e["dataset"]
        assert f.fit.max_abs_error == pytest.approx(e["quadratic_max_abs_error"], abs=TOL)
        assert f.table_max_abs_error == pytest.approx(e["table_max_abs_error"], abs=TOL)
        assert f.record_max_abs_error == pytest.approx(e["record_max_abs_error"], abs=TOL)
        assert f.record_max_abs_error <= evidence["target_abs"], e["dataset"]
        # the per-point table of the notebook holds every supplied point (x > 0)
        assert len(ns["point_errors"][e["dataset"]]) == int((f.x > 0).sum())
    assert ns["evidence_check"]["max |diff| of errors"].max() <= TOL


def test_chen_dab_table_is_the_model_of_record(ns: dict[str, Any]) -> None:
    for d, row in ns["chen"].items():
        assert row["model of record"] == "table", d
        assert row["quadratic max |err| (%)"] > 0.3, d


def test_coefficient_sets_equal_the_stored_file(ns: dict[str, Any]) -> None:
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    by_name = {c["dataset"]: c for c in evidence["coefficients"]}
    table = ns["ghimire_coefficients"]
    path = data_root("generic") / "efficiency" / "ghimire2022_quadratic_loss_fits.csv"
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert sorted(table.index) == sorted(r["component"] for r in rows)
    for r in rows:
        t = table.loc[r["component"]]
        c = by_name[f"ghimire2022_{r['component']}"]
        for k in ("a0_pu", "a1", "a2_pu"):
            assert float(f"{t[k]:.6g}") == float(r[k]) == c[k], (r["component"], k)
        err = max(t["max |err| 5 % grid (%)"], t["max |err| 1 % grid (%)"]) / 100.0
        assert err == pytest.approx(c["max_abs_error"], abs=5e-7)  # stored to 4 decimals in %
    eff = ns["generator_efficiency"]["eta quadratic (%)"].round(1).tolist()
    assert eff == [93.7, 94.4, 94.2, 93.8]  # SOURCES.md, generator_loss


def test_battery_ecm_constants_of_the_examples(ns: dict[str, Any]) -> None:
    ecm = ns["tran_ecm"]
    assert ecm.loc["R0 (ohm)", "cell"] == pytest.approx(3049.948e-6, abs=1e-9)  # SOURCES.md
    for row in ecm.index:
        model, example = ecm.loc[row, "pack 242s63p"], ecm.loc[row, "example (sst_vessel_eems)"]
        assert float(f"{model:.6g}") == example, row


def test_sfoc_hull_of_the_example_genset(ns: dict[str, Any]) -> None:
    hull = ns["hull"]
    assert len(hull.p_w) >= 2
    assert hull.max_dev_g_per_kwh >= 0.0
    assert ns["sfoc_hull"]["segments"] == len(hull.p_w) - 1


def test_notebook_is_not_package_data() -> None:
    package = REPO_ROOT / "src" / "mcpowersimpy"
    assert not list(package.rglob("*.ipynb"))
    assert Path("notebooks") in NOTEBOOK.relative_to(REPO_ROOT).parents
