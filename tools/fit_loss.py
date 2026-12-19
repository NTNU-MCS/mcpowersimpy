"""Write the loss-fit report (quadratic fits against the +-0.3 % absolute target).

    python tools/fit_loss.py                       # generic data -> docs/verification/fit_report.md
                                                   # and @generic/efficiency/fit_evidence.json
    python tools/fit_loss.py --manifest M.yaml --out R.md [--pass-fail] [--evidence E.json]

A manifest is a YAML list of datasets (keys of ``mcpowersimpy.reporting.fit_report.Dataset``;
paths relative to the repository root; optional evidence annotations ``kind``, ``per_unit``,
``proxy``). With ``--evidence`` a manifest run also writes the fit evidence of those datasets for
``mcpowersimpy verify --fit-evidence`` (a case pack's own evidence). Reports and evidence of
project data are kept in the git-ignored project folders; tracked files cover generic data only.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from mcpowersimpy.core.resources import data_root
from mcpowersimpy.reporting.fit_report import (
    GENERIC_NOTE,
    GENERIC_TITLE,
    datasets_from_manifest,
    fit_dataset,
    generic_datasets,
    render_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
SHARE = data_root("mcpowersimpy")  # holds data/generic (the paths of the generic datasets)
GENERIC_EVIDENCE = data_root("generic") / "efficiency" / "fit_evidence.json"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "docs/verification/fit_report.md")
    ap.add_argument("--title", default=GENERIC_TITLE)
    ap.add_argument("--pass-fail", action="store_true", help="report pass or fail only")
    ap.add_argument(
        "--evidence",
        type=Path,
        default=None,
        help="fit evidence for `mcpowersimpy verify` (default for the generic data: "
        "@generic/efficiency/fit_evidence.json; with --manifest only when given)",
    )
    args = ap.parse_args()
    notes = None
    if args.manifest is not None:
        entries = yaml.safe_load(args.manifest.read_text("utf-8"))
        notes = {  # evidence annotations of a case pack (not fields of a fit-report dataset)
            e["name"]: {k: e.pop(k) for k in ("kind", "per_unit", "proxy") if k in e}
            for e in entries
        }
        datasets = datasets_from_manifest(entries)
    else:
        datasets = generic_datasets()
    root = ROOT if args.manifest is not None else SHARE
    fits = [fit_dataset(d, root) for d in datasets]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    note = GENERIC_NOTE if args.manifest is None else ""
    args.out.write_text(
        render_markdown(fits, args.title, not args.pass_fail, note), encoding="utf-8", newline="\n"
    )
    from mcpowersimpy.verification.evidence import build_fit_evidence, dump

    if args.manifest is None:
        out = args.evidence or GENERIC_EVIDENCE
        out.write_text(dump(build_fit_evidence(SHARE)), encoding="utf-8", newline="\n")
    elif args.evidence is not None:
        evidence = build_fit_evidence(ROOT, datasets, notes, coefficient_file=None)
        args.evidence.write_text(dump(evidence), encoding="utf-8", newline="\n")
    for f in fits:
        print(
            f"{f.dataset.name}: quadratic {'pass' if f.fit.passes() else 'fail'}, "
            f"record {f.model_of_record}, within target {'yes' if f.passes() else 'no'}"
        )


if __name__ == "__main__":
    main()
