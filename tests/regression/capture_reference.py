"""Capture regression reference KPIs (run manually, then review and commit the JSON).

Usage (from the repository root):
    python tests/regression/capture_reference.py sst_vessel [--note TEXT]
    python tests/regression/capture_reference.py dewatra_paper [--note TEXT]

A deliberate KPI change (for example a model correction) is re-baselined with this script and
recorded in CHANGELOG.md.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _kpis import CASE_SETS, REFERENCE_DIR, REPO_ROOT, compute_kpis, scenario_sha256  # noqa: E402
from helpers import run_clean_problems, run_in_memory  # noqa: E402


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case_set", choices=sorted(CASE_SETS))
    parser.add_argument("--note", default="", help="free-text provenance note")
    args = parser.parse_args()

    ref_name, cases = CASE_SETS[args.case_set]
    commit = _git("rev-parse", "HEAD")
    dirty = bool(_git("status", "--porcelain", "--", "src"))
    out: dict = {
        "metadata": {
            "case_set": args.case_set,
            "captured_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "git_commit": commit,
            "src_dirty": dirty,
            "note": args.note,
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
            "scenarios": {},
        },
        "cases": {},
    }
    for case_id, rel in cases.items():
        path = REPO_ROOT / rel
        scenario, outputs = run_in_memory(path)
        problems = run_clean_problems(outputs)
        if problems:
            print(f"{case_id}: run not clean: {problems}", file=sys.stderr)
            return 1
        out["cases"][case_id] = compute_kpis(scenario, outputs)
        out["metadata"]["scenarios"][case_id] = {"path": rel, "sha256": scenario_sha256(path)}
        print(case_id, json.dumps({k: round(v, 6) for k, v in out["cases"][case_id].items()}))
        del outputs

    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    target = REFERENCE_DIR / ref_name
    target.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {target.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
