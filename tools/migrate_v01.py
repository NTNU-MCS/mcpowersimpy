"""Convert a v0.1 scenario YAML file to schema v1.

Usage: python tools/migrate_v01.py IN.yaml [-o OUT.yaml] [--validate]

Prints the migration notes to stderr. Comments of the input file are not carried over.
``--validate`` checks the result against schema v1 with the registered unit types.
Rules: ``mcpowersimpy.config.migrate_v01``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from mcpowersimpy.config.migrate_v01 import MigrationError, migrate
from mcpowersimpy.config.schema import validate_scenario


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=None)
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args(argv)

    doc = yaml.safe_load(args.input.read_text(encoding="utf-8")) or {}
    try:
        result = migrate(doc)
    except MigrationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for note in result.notes:
        print(f"note: {note}", file=sys.stderr)
    if args.validate:
        base = (args.output or args.input).parent
        validate_scenario(result.document, base_dir=base)
    text = yaml.safe_dump(result.document, sort_keys=False, allow_unicode=True)
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
