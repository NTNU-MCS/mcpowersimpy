"""Paired runs from the command line (WP5 acceptance; D4.2 Ch. 8): the generic SST vessel
without EEMS (``sst_vessel``, baseline) and with the generic rule-based EEMS
(``sst_vessel_eems``) run through ``mcpowersimpy run``, then ``mcpowersimpy compare``; the gains
regenerated from the run folders equal the in-memory gains of the same scenarios bit for bit, and
the pair is fair (same loads and time base; the BESS of the EEMS case is reported through the
SoC-corrected energy gain)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import EXAMPLES, run_in_memory

from mcpowersimpy.reporting.compare import compare_books

BASE = EXAMPLES / "sst_vessel" / "sst_vessel.yaml"
EEMS = EXAMPLES / "sst_vessel" / "sst_vessel_eems.yaml"


def _cli(*args: str) -> None:
    subprocess.check_call([sys.executable, "-m", "mcpowersimpy", *args])


def _short(tmp: Path, base: Path, steps: int) -> Path:
    path = tmp / f"{base.stem}_short.yaml"
    path.write_text(
        f"extends: {base.as_posix()}\nmeta:\n  name: {base.stem}_short\n"
        f"runtime:\n  steps: {steps}\n",
        encoding="utf-8",
    )
    return path


def _pair(tmp_path: Path, base: Path, opt: Path) -> dict:
    _cli("run", str(base), "--out", str(tmp_path / "base"))
    _cli("run", str(opt), "--out", str(tmp_path / "opt"))
    weights = tmp_path / "weights.yaml"
    weights.write_text("alpha_cyc: 1.0\nalpha_rate: 0.5\n", encoding="utf-8")
    _cli(
        "compare",
        str(tmp_path / "base"),
        str(tmp_path / "opt"),
        "--out",
        str(tmp_path / "cmp"),
        "--weights",
        str(weights),
        "--strict",
    )
    res = json.loads((tmp_path / "cmp" / "compare.json").read_text(encoding="utf-8"))
    _, ob = run_in_memory(base)
    _, oo = run_in_memory(opt)
    mem = compare_books(
        ob.summary["kpis"]["book"],
        oo.summary["kpis"]["book"],
        {"alpha_cyc": 1.0, "alpha_rate": 0.5},
    )
    assert res["fair"] and all(c["ok"] for c in res["fairness"])
    assert res["gains"] == json.loads(json.dumps(mem["gains"]))  # bit for bit
    assert res["health_inputs"] == json.loads(json.dumps(mem["health_inputs"]))
    assert (tmp_path / "cmp" / "compare.md").is_file()
    assert (tmp_path / "cmp" / "compare.csv").is_file()
    return res


@pytest.mark.slow  # 4 runs of 7000 steps (about 60 s); compare CLI fast checks: test_cli_tools.py
def test_paired_runs_short(tmp_path: Path) -> None:
    """First 7000 s: the EEMS discharges the BESS in the first peak (the SoC is not restored in
    the window), so the fuel gain is positive while the SoC-corrected energy gain is close to
    zero. The baseline has no BESS, so the BESS-life gain is not defined."""
    res = _pair(tmp_path, _short(tmp_path, BASE, 7000), _short(tmp_path, EEMS, 7000))
    g = res["gains"]
    assert g["fuel"]["gain"] == pytest.approx(0.013685011285344828, rel=1e-9)
    assert g["energy_soc_corrected"]["gain"] == pytest.approx(2.123624251149092e-05, rel=1e-6)
    assert g["bess_life"]["base"] is None and g["bess_life"]["gain"] is None
    assert g["bess_life"]["opt"] > 0.0
    assert g["h2"]["gain"] is None and g["fc_life"]["gain"] is None  # no fuel cell
    # Report regeneration from a run folder.
    _cli("report", str(tmp_path / "opt"))
    assert (tmp_path / "opt" / "report" / "kpi_report.md").is_file()


@pytest.mark.slow
def test_paired_runs_full(tmp_path: Path) -> None:
    """Full 6 h missions of the two SST vessel examples (``docs/verification/generic_eems.md``)."""
    res = _pair(tmp_path, BASE, EEMS)
    assert res["gains"]["fuel"]["base"] == pytest.approx(905.0652059988239, rel=1e-12)
    assert res["gains"]["fuel"]["opt"] == pytest.approx(907.0635846257057, rel=1e-12)
