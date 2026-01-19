import argparse
from pathlib import Path

from mcpowersimpy.config.loader import load_scenario
from mcpowersimpy.core.runtime import run_scenario
from mcpowersimpy.adapters.io_export import export_run_artifacts


def main() -> int:
    parser = argparse.ArgumentParser(prog="mcpowersimpy-run")
    parser.add_argument("scenario", type=str, help="Path to YAML scenario file")
    parser.add_argument("--out", type=str, default="outputs/run", help="Output folder")
    args = parser.parse_args()

    scenario_path = Path(args.scenario)
    out_dir = Path(args.out)

    scenario = load_scenario(scenario_path)
    outputs = run_scenario(scenario)

    export_run_artifacts(out_dir, summary=outputs.summary, timeseries=outputs.timeseries)
    print(f"[mcpowersimpy] Wrote outputs to: {out_dir.resolve()}")
    return 0
