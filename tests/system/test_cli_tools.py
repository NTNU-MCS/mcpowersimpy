"""Command line tools of WP5: sweep, compare (fairness), report regeneration."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import GENERIC_SCENARIOS

from mcpowersimpy.config.sweep import build_cases, parse_set, set_path
from mcpowersimpy.kpi.book import from_run

SMALL = GENERIC_SCENARIOS / "units" / "dc_link_converter.yaml"
FC_TRIP = GENERIC_SCENARIOS / "subsystems" / "fc_bess_lvdc_trip.yaml"


def _cli(*args: str) -> int:
    return subprocess.call([sys.executable, "-m", "mcpowersimpy", *args])


def test_sweep_grid_and_zip(tmp_path: Path) -> None:
    out = tmp_path / "sw"
    rc = _cli(
        "sweep",
        str(SMALL),
        "--set",
        "units.hotel_load.params.p_w=5000,20000",
        "--set",
        "runtime.steps=2,4",
        "--out",
        str(out),
        "--format",
        "csv",
    )
    assert rc == 0
    summary = json.loads((out / "sweep.json").read_text(encoding="utf-8"))
    assert [c["settings"] for c in summary["cases"]] == [
        {"units.hotel_load.params.p_w": 5000, "runtime.steps": 2},
        {"units.hotel_load.params.p_w": 5000, "runtime.steps": 4},
        {"units.hotel_load.params.p_w": 20000, "runtime.steps": 2},
        {"units.hotel_load.params.p_w": 20000, "runtime.steps": 4},
    ]
    with (out / "sweep.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    served = [float(r["book.energy.load_served_kwh"]) for r in rows]
    # served = p_w * steps * 0.1 s / 3.6e6
    assert served == pytest.approx(
        [5000 * 0.2 / 3.6e6, 5000 * 0.4 / 3.6e6, 20000 * 0.2 / 3.6e6, 20000 * 0.4 / 3.6e6]
    )
    assert (out / "case_002" / "run.json").is_file() and (out / "case_002" / "case.json").is_file()
    cases = build_cases([parse_set("a.b=1,2"), parse_set("c=x,y")], "zip")
    assert cases == [{"a.b": 1, "c": "x"}, {"a.b": 2, "c": "y"}]
    with pytest.raises(ValueError, match="same number of values"):
        build_cases([parse_set("a=1,2"), parse_set("b=1")], "zip")
    doc = {"units": [{"name": "u", "params": {}}]}
    set_path(doc, "units.u.params.x", 1.5)
    assert doc["units"][0]["params"]["x"] == 1.5
    with pytest.raises(KeyError, match="no item named 'v'"):
        set_path(doc, "units.v.params.x", 1.0)
    # A failing case is reported and the sweep goes on.
    rc = _cli(
        "sweep",
        str(SMALL),
        "--set",
        "units.hotel_load.params.p_w=-1,5000",
        "--out",
        str(tmp_path / "bad"),
    )
    bad = json.loads((tmp_path / "bad" / "sweep.json").read_text(encoding="utf-8"))
    assert rc == 1 and "error" in bad["cases"][0] and "kpis" in bad["cases"][1]


def test_compare_unfair_pair_and_strict(tmp_path: Path) -> None:
    assert _cli("run", str(SMALL), "--out", str(tmp_path / "a")) == 0
    assert _cli("run", str(FC_TRIP), "--out", str(tmp_path / "b")) == 0
    assert (
        _cli("compare", str(tmp_path / "a"), str(tmp_path / "b"), "--out", str(tmp_path / "c")) == 0
    )
    res = json.loads((tmp_path / "c" / "compare.json").read_text(encoding="utf-8"))
    assert not res["fair"]
    failed = {c["check"] for c in res["fairness"] if not c["ok"]}
    assert {"same dt and steps", "load demand equal (rel 1e-9)"} <= failed
    assert "not fair" in (tmp_path / "c" / "compare.md").read_text(encoding="utf-8")
    rc = _cli(
        "compare",
        str(tmp_path / "a"),
        str(tmp_path / "b"),
        "--out",
        str(tmp_path / "c"),
        "--strict",
    )
    assert rc == 2


def test_report_recomputes_the_book(tmp_path: Path) -> None:
    """A run folder without a book (as written before WP5) gets the book recomputed from the
    logged channels; for the standard profile the result is marked approximate."""
    assert _cli("run", str(FC_TRIP), "--out", str(tmp_path / "r")) == 0
    rec_path = tmp_path / "r" / "run.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    engine_book = rec["kpis"].pop("book")
    rec_path.write_text(json.dumps(rec), encoding="utf-8")
    assert _cli("report", str(tmp_path / "r")) == 0
    text = (tmp_path / "r" / "report" / "kpi_report.md").read_text(encoding="utf-8")
    assert "recomputed (approximate" in text
    book = from_run(tmp_path / "r")
    # Channels of the standard profile cover the energy, fuel and storage sections exactly.
    assert book["energy"] == engine_book["energy"]
    assert book["h2"] == engine_book["h2"]
    assert book["storage"] == engine_book["storage"]
    events = (tmp_path / "r" / "report" / "event_log.md").read_text(encoding="utf-8")
    assert "lifecycle" in events and "fc_trip" in events
