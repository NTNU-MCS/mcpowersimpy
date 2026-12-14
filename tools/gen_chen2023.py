"""Split the digitised Chen et al. (2023) DAB efficiency curve into one file per direction.

    python tools/gen_chen2023.py

Reads share/data/generic/converters/dab_chen2023_4kv1kv.csv (both directions, signed power) and writes
share/data/generic/converters/dab_chen2023_forward_pu.csv and dab_chen2023_reverse_pu.csv with the
columns ``load_pu`` (|power| in pu of the 200 kW prototype rating, ascending) and ``eta``, for
the ``forward`` and ``reverse`` parts of a ``directional`` efficiency (``pwl_csv_1d``; give
``rating_w`` for a converter of another size). Values are copied, not refitted. Forward is
primary (MV) to secondary (LV), as in the source.
"""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONV = (
    ROOT
    / "src"
    / "mcpowersimpy"
    / "share"
    / "src"
    / "mcpowersimpy"
    / "share"
    / "data"
    / "generic"
    / "converters"
)
SOURCE = CONV / "dab_chen2023_4kv1kv.csv"
DIRECTIONS = {"forward": "forward_mv_to_lv", "reverse": "reverse_lv_to_mv"}


def split_rows(rows: list[dict[str, str]]) -> dict[str, list[tuple[str, str]]]:
    """Rows (load_pu, eta) per direction, |p_pu| ascending, as printed in the source file."""
    out: dict[str, list[tuple[str, str]]] = {}
    for name, label in DIRECTIONS.items():
        pts = [(r["p_pu"].lstrip("-"), r["eta"]) for r in rows if r["direction"] == label]
        pts.sort(key=lambda p: float(p[0]))
        if len(pts) < 2 or len({p[0] for p in pts}) != len(pts):
            raise ValueError(f"{SOURCE.name}: direction {label} needs >= 2 distinct points")
        out[name] = pts
    return out


def main() -> None:
    with SOURCE.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for name, pts in split_rows(rows).items():
        lines = ["load_pu,eta"] + [f"{x},{e}" for x, e in pts]
        out = CONV / f"dab_chen2023_{name}_pu.csv"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print(f"{out.relative_to(ROOT).as_posix()}: {len(pts)} points")


if __name__ == "__main__":
    main()
