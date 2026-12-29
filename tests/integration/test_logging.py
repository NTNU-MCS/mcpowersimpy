"""Logging of v1 runs: profiles, decimation, declared channels, writers, run record, report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from helpers import FIXTURES, REPO_ROOT
from ideal_units import IdealLoad, LoadParams, ideal_registry

from mcpowersimpy.config.overlay import load_document, load_scenario_v1
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.io.run_record import text_sha256
from mcpowersimpy.io.writers import read_timeseries, write_run, write_timeseries

SCENARIO = FIXTURES / "subsystems" / "bess_charge.yaml"


def _run(path: Path = SCENARIO, **logging: Any):
    doc = load_document(path)
    if logging:
        doc["logging"] = logging
    sc = validate_scenario(doc, base_dir=path.parent)
    return sc, Engine(sc).run()


def test_profiles_select_nested_channel_sets() -> None:
    names = {p: set(_run(profile=p)[1].timeseries.names) for p in ("kpi", "standard", "full")}
    assert names["kpi"] < names["standard"] < names["full"]
    assert "unit.battery_pack.soc" in names["kpi"] and "unit.battery_pack.dc.P_W" in names["kpi"]
    assert "unit.battery_pack.dc.p_pu" not in names["kpi"]
    assert "supervisor.bess_charge_draw_w" in names["standard"] - names["kpi"]
    assert names["full"] - names["standard"] == {
        "solver.iterations",
        *(f"bus.{b}.p_residual_w" for b in ("MVDC", "LVDC", "ESS_DC")),
    }
    _, out = _run(profile="kpi", channels=["unit.battery_pack.*", "supervisor.*"])
    assert "unit.battery_pack.dc.p_pu" in out.timeseries
    assert "supervisor.bess_charge_draw_w" in out.timeseries


def test_decimation_records_every_nth_step_and_keeps_the_kpis() -> None:
    _, every = _run()
    _, dec = _run(decimation=7)
    assert len(every.timeseries) == 40 and len(dec.timeseries) == 6  # k = 0, 7, ..., 35
    np.testing.assert_array_equal(dec.timeseries.column("t_s"), every.timeseries.column("t_s")[::7])
    assert dec.summary["kpis"] == every.summary["kpis"]  # integrated every step
    assert dec.summary["logging"] == {
        "profile": "standard",
        "decimation": 7,
        "channels": len(dec.timeseries.names),
        "rows": 6,
    }


class _ChattyLoad(IdealLoad):
    def commit(self, ctx, flows, dt_s):
        return {**super().commit(ctx, flows, dt_s), "undeclared": 1.0}


def test_a_unit_must_return_exactly_its_declared_channels() -> None:
    reg = ideal_registry()
    reg.register(_ChattyLoad, LoadParams)
    doc = {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": 1},
        "buses": [{"name": "B", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6}],
        "units": [
            {"name": "s", "type": "IdealSource", "bus": "B", "mode": "Vdc"},
            {"name": "l", "type": "_ChattyLoad", "bus": "B", "params": {"p_w": 1.0}},
        ],
    }
    with pytest.raises(ValueError, match="unit 'l': metrics .* differ from its declared"):
        Engine(validate_scenario(doc, registry=reg), reg).run()


@pytest.mark.parametrize("fmt", ["parquet", "csv"])
def test_writers_round_trip(tmp_path: Path, fmt: str) -> None:
    _, out = _run()
    ts = out.timeseries
    path = write_timeseries(ts, tmp_path / f"ts.{fmt}", fmt)
    df = read_timeseries(path)
    assert list(df.columns) == ts.names
    for name in ts.names:
        np.testing.assert_array_equal(df[name].to_numpy(), ts.column(name))  # exact


def test_run_record(tmp_path: Path) -> None:
    # Overlay with CRLF line endings: the hashes are over LF-normalized text.
    base = tmp_path / "base.yaml"  # data paths made absolute (outside the repository)
    data_dir = (REPO_ROOT / "data").as_posix()
    base.write_text(
        SCENARIO.read_text(encoding="utf-8").replace("data/", data_dir + "/"), encoding="utf-8"
    )
    top = tmp_path / "top.yaml"
    top.write_bytes(b"extends: base.yaml\r\nmeta:\r\n  name: top\r\n")
    sc = load_scenario_v1(top)
    out = Engine(sc).run()
    paths = write_run(tmp_path / "out", sc, out, top, "csv", wall_time_s=1.25)
    assert paths["timeseries"].name == "timeseries.csv"
    rec = json.loads(paths["run"].read_text(encoding="utf-8"))
    assert rec["record_version"] == 2 and rec["wall_time_s"] == 1.25
    assert rec["scenario"]["name"] == "top"
    files = rec["scenario"]["files"]
    assert [Path(f["path"]).name for f in files] == ["top.yaml", "base.yaml"]
    assert files[0]["sha256"] == text_sha256(top)
    lf = tmp_path / "lf.yaml"
    lf.write_bytes(top.read_bytes().replace(b"\r\n", b"\n"))
    assert text_sha256(lf) == files[0]["sha256"]
    assert rec["runtime"]["seed"] == sc.runtime.seed and rec["runtime"]["solver"]["tol_pu"] > 0
    assert rec["logging"]["format"] == "csv" and rec["logging"]["rows"] == 40
    assert rec["kpis"]["total_unserved_energy_kwh"] == 0.0
    assert {u["name"] for u in rec["units"]} >= {"battery_pack", "lvdc_ess_conv"}
    # Bus bases (D4.2 Sec. 3.4, package review S3) equal the scenario.
    assert rec["buses"] == {
        b.name: {
            "kind": b.kind,
            "v_base_v": b.v_base_v,
            "s_base_va": b.s_base_va,
            "f_base_hz": b.f_base_hz,
        }
        for b in sc.buses
    }
    # Ratings: battery nominal capacity and E_nom = Q_nom V_nom; converter window on dc_out.
    units = {u["name"]: u for u in rec["units"]}
    bat = units["battery_pack"]["ratings"]
    params = next(u.params for u in sc.units if u.name == "battery_pack")
    assert bat["q_nom_ah"] == params.get("q_nom_ah", 1000.0) == bat["i_1c_a"]
    assert bat["e_nom_wh"] == bat["q_nom_ah"] * bat["v_nom_v"]
    conv = units["lvdc_ess_conv"]["ratings"]
    assert conv["rating_port"] == "dc_out" and conv["p_max_w"] > 0.0
    assert rec["pms_events"] == []  # no state machine in this scenario
    assert rec["software"]["mcpowersimpy"]
    assert {"numpy", "pandas", "pydantic", "pyarrow", "python"} <= set(rec["software"])
    assert rec["git"] is None or len(rec["git"]["commit"]) == 40
    for entry in rec["provenance"]:  # relative when below the working directory
        assert entry["path"].startswith("src/mcpowersimpy/share/data/generic/")


def test_report_on_a_v1_run(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    from mcpowersimpy.reporting.report_run import generate_report

    path = FIXTURES / "systems" / "full_chain_bess.yaml"
    sc = load_scenario_v1(path)
    write_run(tmp_path, sc, Engine(sc).run(), path)
    generate_report(tmp_path)
    report = (tmp_path / "report" / "kpi_report.md").read_text(encoding="utf-8")
    assert "Total fuel consumed" in report
    assert (tmp_path / "report" / "plots" / "load_and_supply.png").is_file()
