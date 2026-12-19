"""Run record of a v1 run (``run.json``; ``docs/modules/logging.md``).

The record makes a run traceable and repeatable:

| Key | Content |
|---|---|
| ``record_version`` | 2 (WP5: ``buses``, unit ``ratings``, ``pms_events``) |
| ``created_utc``, ``wall_time_s`` | time of writing (ISO 8601, UTC) and run time |
| ``software`` | package, Python, numpy, pandas, pydantic and pyarrow versions, platform |
| ``git`` | commit and ``dirty`` flag of the source tree, or null outside a git checkout |
| ``scenario`` | name, schema version, scenario file and its bases with SHA-256 (LF text) |
| ``runtime`` | dt, steps, seed, fidelity, initialization, solver settings |
| ``logging`` | profile, format, decimation, channels, rows, time-series file |
| ``buses`` | per bus: kind, ``v_base_v``, ``s_base_va``, ``f_base_hz`` (null for DC; D4.2 Sec. 3.4) |
| ``units`` | name, type, category, initial mode, ports, output port and ``ratings`` (SI) of every unit |
| ``provenance`` | data files read by the units: unit, kind, path, SHA-256 |
| ``kpis``, ``events``, ``pms_events``, ``lifecycle_events`` | run KPIs and event logs from the engine summary |

Paths are relative to the working directory when they lie below it (no user directories in the
record of a run started in the repository).
"""

from __future__ import annotations

import hashlib
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RECORD_VERSION = 2


def text_sha256(path: Path | str) -> str:
    """SHA-256 of a text file with line endings normalised to LF (same on all platforms)."""
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def git_info(directory: Path | None = None) -> dict[str, Any] | None:
    """Commit and dirty flag of the git checkout holding ``directory`` (default: the package)."""
    here = directory or Path(__file__).resolve().parent

    def git(*args: str) -> str:
        out = subprocess.run(
            ["git", "-C", str(here), *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return out.stdout.strip()

    try:
        commit = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.SubprocessError):
        return None
    return {"commit": commit, "dirty": dirty}


def _versions() -> dict[str, str]:
    import numpy
    import pydantic

    import mcpowersimpy

    out = {
        "mcpowersimpy": mcpowersimpy.__version__,
        "python": sys.version.split()[0],
        "numpy": numpy.__version__,
        "pydantic": pydantic.VERSION,
        "platform": platform.platform(),
    }
    for name in ("pandas", "pyarrow"):
        try:
            out[name] = __import__(name).__version__
        except ImportError:  # pragma: no cover - both are dependencies
            pass
    return out


def build_run_record(
    scenario: Any,
    outputs: Any,
    scenario_path: Path | str | None = None,
    wall_time_s: float | None = None,
    log_format: str | None = None,
    timeseries_file: str | None = None,
) -> dict[str, Any]:
    """Run record of a finished v1 run (``outputs``: ``EngineOutputs``)."""
    from mcpowersimpy.config.overlay import document_chain

    files = []
    if scenario_path is not None:
        files = [{"path": _rel(p), "sha256": text_sha256(p)} for p in document_chain(scenario_path)]
    rt = scenario.runtime
    summary = outputs.summary
    log = dict(summary.get("logging", {}))
    log["format"] = log_format or scenario.logging.format
    log["file"] = timeseries_file
    return {
        "record_version": RECORD_VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wall_time_s": wall_time_s,
        "software": _versions(),
        "git": git_info(),
        "scenario": {
            "name": scenario.meta.name,
            "schema_version": scenario.schema_version,
            "files": files,
        },
        "runtime": {
            "dt_s": rt.dt_s,
            "steps": rt.steps,
            "seed": rt.seed,
            "fidelity": rt.fidelity,
            "initialization": rt.initialization,
            "solver": rt.solver.model_dump(),
        },
        "logging": log,
        "buses": summary.get("bus_info", {}),
        "units": summary.get("unit_info", []),
        "provenance": [
            {**e, "path": _rel(Path(e["path"]))} if "path" in e else dict(e)
            for e in summary.get("provenance", [])
        ],
        "kpis": summary.get("kpis", {}),
        "events": summary.get("events", []),
        "pms_events": summary.get("pms_events", []),
        "lifecycle_events": summary.get("lifecycle_events", []),
    }
