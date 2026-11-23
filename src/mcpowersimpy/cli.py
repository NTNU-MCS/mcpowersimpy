"""Command line: ``mcpowersimpy-run SCENARIO.yaml [--out DIR] [--format parquet|csv]``."""

import argparse
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="mcpowersimpy-run")
    parser.add_argument("scenario", type=str, help="Path to a schema v1 YAML scenario file")
    parser.add_argument("--out", type=str, default="outputs/run", help="Output folder")
    parser.add_argument(
        "--format",
        choices=("parquet", "csv"),
        default=None,
        help="time-series format (default: logging.format of the scenario, parquet)",
    )
    args = parser.parse_args()

    from mcpowersimpy.config.overlay import load_scenario_v1
    from mcpowersimpy.core.engine import run_scenario_v1
    from mcpowersimpy.io.writers import write_run

    scenario_path = Path(args.scenario)
    out_dir = Path(args.out)
    scenario = load_scenario_v1(scenario_path)  # v0.1 files: convert with tools/migrate_v01.py
    t0 = time.perf_counter()
    outputs = run_scenario_v1(scenario)
    wall = time.perf_counter() - t0
    write_run(out_dir, scenario, outputs, scenario_path, args.format, wall)
    print(f"[mcpowersimpy] Wrote outputs to: {out_dir.resolve()}")
    return 0
