import argparse
from pathlib import Path

import yaml

from mcpowersimpy.adapters.io_export import export_run_artifacts


def is_schema_v1(path: Path) -> bool:
    """True if the scenario file (or the base it extends) declares ``schema_version: 1``."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return isinstance(data, dict) and (data.get("schema_version") == 1 or "extends" in data)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mcpowersimpy-run")
    parser.add_argument("scenario", type=str, help="Path to YAML scenario file")
    parser.add_argument("--out", type=str, default="outputs/run", help="Output folder")
    parser.add_argument(
        "--engine",
        choices=("auto", "v0.1", "v1"),
        default="auto",
        help="v1: unit contract and network balance (schema v1 scenarios); v0.1: legacy engine "
        "(v0.1 scenario format, removed in WP1 step 7); auto (default): v1 if the file has "
        "'schema_version: 1', else v0.1.",
    )
    args = parser.parse_args()

    scenario_path = Path(args.scenario)
    out_dir = Path(args.out)

    engine = args.engine
    if engine == "auto":
        engine = "v1" if is_schema_v1(scenario_path) else "v0.1"
    if engine == "v1":
        from mcpowersimpy.config.overlay import load_scenario_v1
        from mcpowersimpy.core.engine import run_scenario_v1

        outputs = run_scenario_v1(load_scenario_v1(scenario_path))
    else:
        from mcpowersimpy.config.loader import load_scenario
        from mcpowersimpy.core.runtime import run_scenario

        outputs = run_scenario(load_scenario(scenario_path))

    export_run_artifacts(out_dir, summary=outputs.summary, timeseries=outputs.timeseries)
    print(f"[mcpowersimpy] Wrote outputs to: {out_dir.resolve()}")
    return 0
