"""Write the loss-fit report (quadratic fits against the +-0.3 % absolute target).

    python tools/fit_loss.py                       # generic data -> docs/verification/wp2_fit_report.md
    python tools/fit_loss.py --manifest M.yaml --out R.md [--values|--pass-fail]

A manifest is a YAML list of datasets (keys of ``mcpowersimpy.reporting.fit_report.Dataset``;
paths relative to the repository root). Reports of project data are kept in the git-ignored
project folders; tracked reports cover generic data only.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from mcpowersimpy.reporting.fit_report import (
    datasets_from_manifest,
    fit_dataset,
    generic_datasets,
    render_markdown,
)

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "docs/verification/wp2_fit_report.md")
    ap.add_argument("--title", default="WP2 loss-fit report: generic efficiency data")
    ap.add_argument("--pass-fail", action="store_true", help="report pass or fail only")
    args = ap.parse_args()
    if args.manifest is not None:
        datasets = datasets_from_manifest(yaml.safe_load(args.manifest.read_text("utf-8")))
    else:
        datasets = generic_datasets()
    fits = [fit_dataset(d, ROOT) for d in datasets]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_markdown(fits, args.title, not args.pass_fail), encoding="utf-8")
    for f in fits:
        print(
            f"{f.dataset.name}: quadratic {'pass' if f.fit.passes() else 'fail'}, "
            f"record {f.model_of_record}, within target {'yes' if f.passes() else 'no'}"
        )


if __name__ == "__main__":
    main()
