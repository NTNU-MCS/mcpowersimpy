"""Verification of a run folder (``mcpowersimpy verify RUN_DIR``; WP8).

Reads ``run.json`` and the time series, reloads the scenario from the recorded file chain (its
LF SHA-256 must equal the recorded values, otherwise the run does not belong to the files) or
from ``--scenario``, forms the verdicts (``verification.verdict``) and writes ``verify.json`` and
``verify.md`` into the run folder. The checks need the unit and bus channels of the logging
profile ``standard`` or ``full`` at decimation 1.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from mcpowersimpy.verification.verdict import fingerprint, render_markdown, verify


class _Frame:
    """Time-series view of a DataFrame with the engine's ``names`` / ``column`` interface."""

    def __init__(self, df: Any) -> None:
        self._df = df
        self.names = list(df.columns)

    def column(self, name: str) -> np.ndarray:
        return self._df[name].to_numpy(dtype=float)


class RunFolderOutputs:
    """Engine-output view of a run folder (summary and time series)."""

    def __init__(self, rec: dict[str, Any], df: Any) -> None:
        self.summary = {
            **rec,
            "dt": rec["runtime"]["dt_s"],
            "unit_info": rec["units"],
            "bus_info": rec.get("buses") or {},
            "logging": rec.get("logging") or {},
        }
        self.timeseries = _Frame(df)


def load_run(run_dir: Path) -> tuple[dict[str, Any], RunFolderOutputs]:
    from mcpowersimpy.io.writers import read_timeseries

    path = run_dir / "run.json"
    if not path.exists():
        raise FileNotFoundError(f"no run.json in {run_dir}")
    rec = json.loads(path.read_text(encoding="utf-8"))
    log = rec.get("logging") or {}
    if log.get("profile") == "kpi" or int(log.get("decimation", 1)) != 1:
        raise ValueError(
            f"{run_dir}: verify needs the logging profile standard or full at decimation 1 "
            f"(run: profile {log.get('profile')}, decimation {log.get('decimation')})"
        )
    df = read_timeseries(run_dir / (log.get("file") or "timeseries.parquet"))
    return rec, RunFolderOutputs(rec, df)


def scenario_of(rec: dict[str, Any], override: Path | None) -> tuple[Any, Path]:
    """The run's scenario: ``override`` or the recorded top file; the LF SHA-256 of the file chain
    must equal the run record."""
    from mcpowersimpy.config.overlay import document_chain, load_scenario_v1
    from mcpowersimpy.io.run_record import text_sha256

    files = (rec.get("scenario") or {}).get("files") or []
    if override is None:
        if not files:
            raise ValueError("run.json records no scenario file; pass --scenario")
        override = Path(files[0]["path"])
        if not override.exists():
            raise FileNotFoundError(f"scenario file {override} not found; pass --scenario")
    got = [text_sha256(p) for p in document_chain(override)]
    want = [f["sha256"] for f in files]
    if want and got != want:
        raise ValueError(
            f"scenario {override} (chain SHA-256 {[g[:12] for g in got]}) differs from the run "
            f"record ({[w[:12] for w in want]}): the run does not belong to these files"
        )
    return load_scenario_v1(override), override


def verify_run_dir(
    run_dir: Path | str,
    scenario_path: Path | str | None = None,
    evidence_paths: list[Path] | None = None,
    dt_paths: list[Path] | None = None,
) -> dict[str, Any]:
    run_dir = Path(run_dir)
    rec, outputs = load_run(run_dir)
    scenario, path = scenario_of(rec, Path(scenario_path) if scenario_path else None)
    shas = [f["sha256"] for f in (rec.get("scenario") or {}).get("files") or []]
    res = verify(
        scenario,
        outputs,
        fingerprint_sha=fingerprint(shas) if shas else None,
        evidence_paths=evidence_paths,
        dt_paths=dt_paths,
    )
    res["scenario_file"] = path.as_posix()
    (run_dir / "verify.json").write_text(
        json.dumps(res, indent=1, default=str) + "\n", encoding="utf-8", newline="\n"
    )
    (run_dir / "verify.md").write_text(render_markdown(res), encoding="utf-8", newline="\n")
    return res
