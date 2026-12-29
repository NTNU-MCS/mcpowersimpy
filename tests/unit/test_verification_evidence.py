"""Verification (D4.2 Ch. 8 checks): fit-evidence classification (item 4), declared
outcomes (item 3), dt-study lookup (item 5) and the tracked evidence file."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import FIXTURES, REPO_ROOT, run_in_memory

from mcpowersimpy.config.schema import VerificationSpec
from mcpowersimpy.core.resources import data_root
from mcpowersimpy.verification import evidence as ev
from mcpowersimpy.verification.checks import verify_run
from mcpowersimpy.verification.verdict import chain_fingerprint, verify


def _entry(**kw):
    e = {
        "dataset": "d",
        "file": "data/x.csv",
        "kind": "published",
        "per_unit": False,
        "table_max_abs_error": 0.0,
        "record_max_abs_error": 0.0,
        "proxy": {},
    }
    e.update(kw)
    return e


def test_classification_of_sources() -> None:
    assert ev._classify(None, "DcDcConverter", "table_max_abs_error")["verdict"] == "N/A"
    c = ev._classify(_entry(per_unit=True), "DcDcConverter", "table_max_abs_error")
    assert (c["verdict"], c["flags"]) == ("PASS", ["scaled"])
    c = ev._classify(_entry(table_max_abs_error=0.004), "DcDcConverter", "table_max_abs_error")
    assert c["verdict"] == "FAIL"
    c = ev._classify(_entry(kind="synthetic"), "DcDcConverter", "table_max_abs_error")
    assert c["verdict"] == "N/A" and "synthetic" in c["reason"]
    prox = _entry(proxy={"drive_chain": "outside its class"})
    assert ev._classify(prox, "drive_chain", "table_max_abs_error")["flags"] == ["proxy"]
    assert ev._classify(prox, "LvdcLvacInverter", "table_max_abs_error")["verdict"] == "PASS"


def test_sources_by_file_and_coefficients() -> None:
    evidence = {
        "files": [_entry(file="data/generic/a.csv", dataset="a")],
        "coefficients": [
            {
                "dataset": "g",
                "a0_pu": 0.01,
                "a1": 0.02,
                "a2_pu": 0.03,
                "kind": "published",
                "max_abs_error": 0.001,
                "proxy": {},
            }
        ],
    }
    unit_info = [
        {"name": "c", "type": "DcDcConverter", "category": "converter"},
        {"name": "g", "type": "ACGeneratorSet", "category": "producer"},
        {"name": "t", "type": "AcTransformer", "category": "converter"},
    ]
    prov = [{"unit": "c", "kind": "efficiency_curve", "path": "C:\\repo\\data\\generic\\a.csv"}]
    sc = SimpleNamespace(
        units=[
            SimpleNamespace(
                name="g",
                type="ACGeneratorSet",
                params={
                    "generator_loss": {
                        "type": "quadratic_loss_pu",
                        "a0_pu": 0.01,
                        "a1": 0.02,
                        "a2_pu": 0.03,
                    }
                },
            ),
            SimpleNamespace(name="c", type="DcDcConverter", params={}),
            SimpleNamespace(name="t", type="AcTransformer", params={}),
        ]
    )
    out = ev.loss_map_sources(sc, prov, unit_info, evidence)
    assert out["c"][0]["verdict"] == "PASS"  # matched by path suffix
    assert out["g"][0]["verdict"] == "PASS"  # matched by coefficients
    assert out["t"][0]["verdict"] == "N/A" and "standard" in out["t"][0]["reason"]


def _evidence_diff(a: object, b: object, path: str = "") -> list[str]:
    """Differences between two evidence documents: structure, strings, hashes and flags exact,
    floats within 1e-9 absolute (fit errors are fractions against a 3e-3 target; least-squares
    round-off differs in the last digits between numpy releases)."""
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return [f"{path}: keys {sorted(set(a) ^ set(b))}"]
        return [d for k in a for d in _evidence_diff(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [
            d for i, (u, v) in enumerate(zip(a, b)) for d in _evidence_diff(u, v, f"{path}[{i}]")
        ]
    if isinstance(a, float) and isinstance(b, float):
        return [] if abs(a - b) <= 1e-9 else [f"{path}: {a} != {b}"]
    return [] if a == b and type(a) is type(b) else [f"{path}: {a!r} != {b!r}"]


def test_tracked_fit_evidence_is_current() -> None:
    text = (
        REPO_ROOT / "src/mcpowersimpy/share/data/generic/efficiency/fit_evidence.json"
    ).read_text(encoding="utf-8")
    fresh = json.loads(ev.dump(ev.build_fit_evidence(data_root("mcpowersimpy"))))
    assert _evidence_diff(json.loads(text), fresh) == []


def test_evidence_diff_tolerates_round_off_only() -> None:
    a = {"files": [{"sha256": "x", "err": 4.86560287e-4, "passes": True}]}
    assert (
        _evidence_diff(a, {"files": [{"sha256": "x", "err": 4.86560288e-4, "passes": True}]}) == []
    )
    assert _evidence_diff(a, {"files": [{"sha256": "x", "err": 4.9e-4, "passes": True}]})
    assert _evidence_diff(a, {"files": [{"sha256": "y", "err": 4.86560287e-4, "passes": True}]})
    assert _evidence_diff(a, {"files": [{"sha256": "x", "err": 4.86560287e-4, "passes": 1}]})


def test_declared_outcomes_and_dt_record(tmp_path: Path) -> None:
    """sst_gfm_timeout: one timeout to the safe state, the loads outside the sequence unserved
    (hand value). With the declaration the unserved energy and the timeout are accepted;
    a wrong declared value is a finding of item 3. (The fixture also holds MVDC outside the
    DC-link tolerance for 80 s, a separate item-3 finding not asserted here.)"""
    path = FIXTURES / "systems" / "sst_gfm_timeout.yaml"
    sc, out = run_in_memory(path)
    _, rep = verify_run(sc, out, expected_timeouts=1, check_unserved=False)
    good = VerificationSpec(
        expected_timeouts=1,
        expected_alarms=rep["pms_alarms"],
        expected_unserved_kwh=rep["e_unserved_kwh"],
    )
    fp = chain_fingerprint(path)
    dt_file = tmp_path / "dt.json"
    dt_file.write_text(
        json.dumps({"scenarios": {"x": {"sha256": fp, "verdict": "PASS", "summary": "s"}}}),
        encoding="utf-8",
    )
    res = verify(
        sc.model_copy(update={"verification": good}), out, fingerprint_sha=fp, dt_paths=[dt_file]
    )
    declared = [r for r in res["items"]["3"]["reasons"] if "declared" in r]
    assert res["items"]["1"]["verdict"] == "PASS" and declared == []
    assert not any("unserved energy" in r for r in res["items"]["3"]["reasons"])
    assert res["items"]["5"]["verdict"] == "PASS"
    bad = good.model_copy(update={"expected_unserved_kwh": rep["e_unserved_kwh"] * 1.01})
    res = verify(sc.model_copy(update={"verification": bad}), out, dt_paths=[])
    assert res["items"]["3"]["verdict"] == "FAIL" and not res["verified"]
    assert any("differs from the declared" in r for r in res["items"]["3"]["reasons"])
    assert res["items"]["5"]["verdict"] == "PASS (flagged)"  # not in a dt study
    with pytest.raises(ValueError):
        VerificationSpec(expected_unserved_kwh=-1.0)


def _evidence_file(path: Path, files: list[dict], coefficients: list[dict] | None = None) -> Path:
    path.write_text(
        json.dumps({"schema": 1, "files": files, "coefficients": coefficients or []}),
        encoding="utf-8",
    )
    return path


def test_given_evidence_adds_to_the_packaged_evidence(tmp_path: Path) -> None:
    packaged = ev.default_evidence_paths()
    base = ev.load_evidence(packaged)
    pack = _evidence_file(
        tmp_path / "pack.json", [_entry(file="data/afe/vendor.csv", dataset="vendor", sha256="v1")]
    )
    merged = ev.load_evidence([*packaged, pack, pack])  # the same file twice is read once
    assert len(merged["files"]) == len(base["files"]) + 1
    assert merged["coefficients"] == base["coefficients"]
    assert ev._find_file(merged, "C:/x/data/afe/vendor.csv", None)["dataset"] == "vendor"


def test_duplicate_evidence_entry_is_an_error(tmp_path: Path) -> None:
    packaged = ev.default_evidence_paths()
    first = json.loads(packaged[0].read_text(encoding="utf-8"))["files"][0]
    same_file = _evidence_file(tmp_path / "a.json", [dict(first, dataset="copy", sha256="other")])
    with pytest.raises(ValueError, match="given in both"):
        ev.load_evidence([*packaged, same_file])
    same_sha = _evidence_file(tmp_path / "b.json", [dict(first, file="data/renamed.csv")])
    with pytest.raises(ValueError, match="given in both"):
        ev.load_evidence([*packaged, same_sha])
    coef = json.loads(packaged[0].read_text(encoding="utf-8"))["coefficients"][0]
    same_coef = _evidence_file(tmp_path / "c.json", [], [dict(coef, dataset="copy")])
    with pytest.raises(ValueError, match="coefficient set"):
        ev.load_evidence([*packaged, same_coef])
