"""Command line in process (WP8): run, verify, report, compare and sweep through
``mcpowersimpy.cli.main``, so that the generic EEMS, ``compare`` and ``verify`` are exercised in
the fast tier on every OS and Python version (package review WP7, Sec. 8 item 3).

The SST vessel examples without and with the generic EEMS run 1800-step windows (overlays of the
examples in a temporary folder).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from helpers import EXAMPLES, FIXTURES

from mcpowersimpy.cli import main
from mcpowersimpy.reporting.compare import compare_books
from mcpowersimpy.verification.folder import verify_run_dir

SST = EXAMPLES / "sst_vessel"
SMALL = FIXTURES / "units" / "dc_link_converter.yaml"
WINDOW = 1800


def _extends(base: Path) -> str:
    """``extends`` line with the absolute base path (the temporary folder may be on another drive
    than the checkout, e.g. on Windows CI runners, so no relative path exists)."""
    return f'extends: "{base.resolve().as_posix()}"\n'


def _window(tmp: Path, name: str) -> Path:
    path = tmp / f"{name}.yaml"
    text = _extends(SST / f"{name}.yaml") + f"runtime: {{steps: {WINDOW}}}\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture(scope="module")
def pair(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    tmp = tmp_path_factory.mktemp("pair")
    out = {}
    for key, name in (("base", "sst_vessel"), ("eems", "sst_vessel_eems")):
        run_dir = tmp / key
        assert main(["run", str(_window(tmp, name)), "--out", str(run_dir)]) == 0
        out[key] = run_dir
    return out


def test_compare_in_process_equals_the_books(pair: dict[str, Path], tmp_path: Path) -> None:
    rc = main(["compare", str(pair["base"]), str(pair["eems"]), "--out", str(tmp_path / "cmp")])
    assert rc == 0
    res = json.loads((tmp_path / "cmp" / "compare.json").read_text(encoding="utf-8"))
    books = [
        json.loads((pair[k] / "run.json").read_text(encoding="utf-8"))["kpis"]["book"]
        for k in ("base", "eems")
    ]
    expected = compare_books(*books)
    assert res["fair"] and res["gains"] == json.loads(json.dumps(expected["gains"]))
    assert (tmp_path / "cmp" / "compare.md").is_file()


def test_verify_and_report_in_process(pair: dict[str, Path]) -> None:
    for key in ("base", "eems"):
        assert main(["verify", str(pair[key]), "--strict"]) == 0
        res = json.loads((pair[key] / "verify.json").read_text(encoding="utf-8"))
        assert res["verified"]
        items = {k: v["verdict"] for k, v in res["items"].items()}
        assert items["1"] == items["2"] == items["3"] == "PASS"
        assert items["4"] == "PASS (flagged)"  # AFE and drive-chain proxies flagged
        assert items["6"] == "N/A"
        reason = res["items"]["6"]["reasons"][0]
        assert ("T4.4" in reason) if key == "eems" else (reason == "no EEMS in the scenario")
        units = res["items"]["4"]["units"]
        assert units["afe1"]["verdict"] == "N/A" and units["afe1"]["flags"] == ["proxy"]
        assert units["genset1"]["verdict"] == "PASS"
        assert units["dab1"]["verdict"] == "PASS" and units["dab1"]["flags"] == ["scaled"]
        assert main(["report", str(pair[key])]) == 0
        text = (pair[key] / "report" / "kpi_report.md").read_text(encoding="utf-8")
        assert "## Verification (D4.2 Ch. 8 'verified' list): verified" in text


def test_verify_rejects_a_changed_scenario(pair: dict[str, Path], tmp_path: Path) -> None:
    other = tmp_path / "other.yaml"
    other.write_text(SMALL.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError, match="does not belong"):
        verify_run_dir(pair["eems"], other)


def test_sweep_in_process(tmp_path: Path) -> None:
    rc = main(
        [
            "sweep",
            str(SMALL),
            "--set",
            "units.hotel_load.params.p_w=5000,20000",
            "--set",
            "runtime.steps=2,4",
            "--mode",
            "zip",
            "--out",
            str(tmp_path / "sw"),
        ]
    )
    assert rc == 0
    summary = json.loads((tmp_path / "sw" / "sweep.json").read_text(encoding="utf-8"))
    assert [c["settings"] for c in summary["cases"]] == [
        {"units.hotel_load.params.p_w": 5000, "runtime.steps": 2},
        {"units.hotel_load.params.p_w": 20000, "runtime.steps": 4},
    ]
    served = [c["kpis"]["book.energy.load_served_kwh"] for c in summary["cases"]]
    assert served == pytest.approx([5000 * 0.2 / 3.6e6, 20000 * 0.4 / 3.6e6], rel=1e-12)
    rc = main(
        [
            "sweep",
            str(SMALL),
            "--set",
            "units.hotel_load.params.p_w=-1,5000",
            "--out",
            str(tmp_path / "bad"),
        ]
    )
    bad = json.loads((tmp_path / "bad" / "sweep.json").read_text(encoding="utf-8"))
    assert rc == 1 and "error" in bad["cases"][0] and "kpis" in bad["cases"][1]


def test_verify_needs_the_standard_profile(tmp_path: Path) -> None:
    path = tmp_path / "kpi.yaml"
    path.write_text(_extends(SMALL) + "logging: {profile: kpi}\n", encoding="utf-8")
    assert main(["run", str(path), "--out", str(tmp_path / "r")]) == 0
    with pytest.raises(ValueError, match="profile standard or full"):
        verify_run_dir(tmp_path / "r")
