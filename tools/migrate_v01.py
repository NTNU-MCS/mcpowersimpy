"""Convert a v0.1 scenario YAML file to schema v1.

Usage: python tools/migrate_v01.py IN.yaml [-o OUT.yaml] [--validate]

Prints the migration notes to stderr. Trailing comments of unit parameter lines
(``key: value  # comment``) are carried over to the same parameter of the v1 unit (renamed
parameters included); other comments are not. ``--validate`` checks the result against
schema v1 with the registered unit types. Rules: ``mcpowersimpy.config.migrate_v01``.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

from mcpowersimpy.config.migrate_v01 import V01_TYPE_MAP, MigrationError, migrate
from mcpowersimpy.config.schema import validate_scenario

HEADER = "# Schema v1 scenario, migrated from v0.1 by tools/migrate_v01.py (WP1).\n"

_NAME = re.compile(r"^\s*-\s*name:\s*['\"]?([^'\"#\s]+)")
_KEY_COMMENT = re.compile(r"^\s+([A-Za-z_]\w*):\s*[^#\s][^#]*?\s+#\s?(.*\S)\s*$")
_KEY = re.compile(r"^(\s+)([A-Za-z_]\w*):(.*)$")


def unit_comments(text: str) -> dict[tuple[str, str], str]:
    """Trailing comments of parameter lines per (module name, parameter key)."""
    out: dict[tuple[str, str], str] = {}
    section = ""
    unit = None
    for line in text.splitlines():
        if line and not line[0].isspace() and not line.startswith(("#", "-")):
            section = line.split(":", 1)[0].strip()
            unit = None
            continue
        if section != "modules" or line.lstrip().startswith("#"):
            continue
        m = _NAME.match(line)
        if m:
            unit = m.group(1)
            continue
        m = _KEY_COMMENT.match(line)
        if m and unit is not None:
            out.setdefault((unit, m.group(1)), m.group(2))
    return out


def attach_comments(text: str, comments: dict[tuple[str, str], str]) -> str:
    """Append the comments to the first matching key line of each v1 unit."""
    lines = text.splitlines()
    section = ""
    unit = None
    used: set[tuple[str, str]] = set()
    for i, line in enumerate(lines):
        if line and not line[0].isspace() and not line.startswith("-"):
            section = line.split(":", 1)[0].strip()
            unit = None
            continue
        if section != "units":
            continue
        m = _NAME.match(line)
        if m:
            unit = m.group(1)
            continue
        m = _KEY.match(line)
        if m and unit is not None:
            key = (unit, m.group(2))
            if key in comments and key not in used and m.group(3).strip():
                lines[i] = f"{line}  # {comments[key]}"
                used.add(key)
    return "\n".join(lines) + "\n"


def migrated_text(source: str, doc: dict) -> str:
    """v1 YAML text with the header and the carried-over parameter comments."""
    raw = unit_comments(source)
    types = {
        m.get("name"): m.get("type") for m in (yaml.safe_load(source) or {}).get("modules") or []
    }
    comments: dict[tuple[str, str], str] = {}
    for (unit, key), text in raw.items():
        tm = V01_TYPE_MAP.get(types.get(unit, ""))
        new = tm.rename_params.get(key, key) if tm is not None else key
        comments[(unit, new)] = text
    body = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100)
    return HEADER + attach_comments(body, comments)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=None)
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args(argv)

    source = args.input.read_text(encoding="utf-8")
    doc = yaml.safe_load(source) or {}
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
    text = migrated_text(source, result.document)
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
