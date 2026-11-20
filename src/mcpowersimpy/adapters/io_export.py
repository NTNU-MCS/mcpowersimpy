import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


def export_run_artifacts(out_dir: Path, summary: Dict[str, Any], timeseries: List[Dict[str, Any]]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
    }
    (out_dir / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    if timeseries:
        # stable header order: t_s first, then sorted keys
        keys = sorted({k for row in timeseries for k in row.keys()})
        if "t_s" in keys:
            keys.remove("t_s")
            keys = ["t_s"] + keys

        with (out_dir / "timeseries.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            for row in timeseries:
                w.writerow(row)
