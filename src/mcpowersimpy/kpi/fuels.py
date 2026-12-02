"""Fuel data (WP5): lower calorific value and CO2 conversion factor per fuel.

Table ``@generic/fuels/fuels.csv`` (IMO MEPC.364(79), para. 2.2.1; hydrogen: LHV 120 MJ/kg and
no carbon; provenance in ``data/generic/SOURCES.md``). C_F is the tank-to-wake mass ratio of CO2
to fuel from the fuel's carbon content (t-CO2/t-fuel). A genset references a fuel by name
(``fuel``); its ``co2_kg_per_kg_fuel`` then defaults to C_F.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache

from mcpowersimpy.core.resources import data_root

FUELS_FILE = "fuels/fuels.csv"


@dataclass(frozen=True)
class Fuel:
    name: str
    lhv_mj_per_kg: float
    cf_co2: float  # t-CO2 / t-fuel (= kg/kg)
    source: str


@lru_cache(maxsize=1)
def fuel_table() -> dict[str, Fuel]:
    path = data_root("generic") / FUELS_FILE
    out: dict[str, Fuel] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            name = row["fuel"].strip()
            out[name] = Fuel(
                name, float(row["lhv_mj_per_kg"]), float(row["cf_co2_t_per_t"]), row["source"]
            )
    return out


def get_fuel(name: str) -> Fuel:
    table = fuel_table()
    if name not in table:
        raise ValueError(f"unknown fuel '{name}' (known: {sorted(table)})")
    return table[name]
