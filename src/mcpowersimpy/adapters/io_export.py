import json
from pathlib import Path
from datetime import datetime, timezone


def export_run_artifacts(out_dir: Path, run: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "run": run,
    }
    (out_dir / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
