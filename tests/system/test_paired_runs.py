"""Paired runs from the command line (WP5 acceptance; D4.2 Ch. 8): the baseline C2 (rule-based
peak shaving) and C3 (strategic loading) of the generic SST vessel run through ``mcpowersimpy
run``, then ``mcpowersimpy compare``; the gains regenerated from the run folders equal the
in-memory gains of the same scenarios bit for bit, and the pair is fair."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import EXAMPLES, run_in_memory

from mcpowersimpy.reporting.compare import compare_books

C2 = EXAMPLES / "sst_vessel" / "sst_vessel_c2_bess_peak_shaving.yaml"
C3 = EXAMPLES / "sst_vessel" / "sst_vessel_c3_bess_strategic_loading.yaml"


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


def _pair(tmp_path: Path, c2: Path, c3: Path) -> dict:
    _cli("run", str(c2), "--out", str(tmp_path / "c2"))
    _cli("run", str(c3), "--out", str(tmp_path / "c3"))
    weights = tmp_path / "weights.yaml"
    weights.write_text("alpha_cyc: 1.0\nalpha_rate: 0.5\n", encoding="utf-8")
    _cli(
        "compare",
        str(tmp_path / "c2"),
        str(tmp_path / "c3"),
        "--out",
        str(tmp_path / "cmp"),
        "--weights",
        str(weights),
        "--strict",
    )
    res = json.loads((tmp_path / "cmp" / "compare.json").read_text(encoding="utf-8"))
    _, o2 = run_in_memory(c2)
    _, o3 = run_in_memory(c3)
    mem = compare_books(
        o2.summary["kpis"]["book"],
        o3.summary["kpis"]["book"],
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
    """First 7000 s: both cases discharge in the first peak-support event (5154 to 6321 s on the
    v1 models); C2 then recharges from 6571 s, C3 does not. Both gains are defined and positive:
    BESS life (less throughput in C3) and fuel (C3 ends at a lower SoC; the end-SoC difference is
    reported as information by the fairness checks)."""
    res = _pair(tmp_path, _short(tmp_path, C2, 7000), _short(tmp_path, C3, 7000))
    g = res["gains"]
    assert g["bess_life"]["base"] > 0.0 and g["bess_life"]["opt"] > 0.0
    assert g["bess_life"]["gain"] == pytest.approx(0.2338556091839562, rel=1e-9)  # > 0
    assert g["fuel"]["gain"] == pytest.approx(0.0015991249837203902, rel=1e-9)  # > 0
    assert g["h2"]["gain"] is None and g["fc_life"]["gain"] is None  # no fuel cell
    # Report regeneration from a run folder.
    _cli("report", str(tmp_path / "c3"))
    assert (tmp_path / "c3" / "report" / "kpi_report.md").is_file()


@pytest.mark.slow
def test_paired_runs_full_c2_c3(tmp_path: Path) -> None:
    """Full 6 h missions of the v1 examples (WP7; ``docs/verification/wp5_paired_runs.md``
    records the v0.1-model pair: 766.6980290319619 and 765.8704573904158 kg)."""
    res = _pair(tmp_path, C2, C3)
    assert res["gains"]["fuel"]["base"] == pytest.approx(905.7027762047715, rel=1e-12)
    assert res["gains"]["fuel"]["opt"] == pytest.approx(906.0397026435744, rel=1e-12)
