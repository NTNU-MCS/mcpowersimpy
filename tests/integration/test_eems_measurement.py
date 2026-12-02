"""Measurement layer in a run (WP5): the baseline ``SocChargePlan`` reads the battery SoC through
the legacy view, which applies latency and noise; without rules the run is unchanged."""

from __future__ import annotations

import copy

import numpy as np
from helpers import GENERIC_SCENARIOS

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine

PATH = GENERIC_SCENARIOS / "subsystems" / "bess_charge.yaml"


def _run(observation: dict | None):
    doc = copy.deepcopy(load_document(PATH))
    if observation is not None:
        doc["supervisor"]["observation"] = observation
    sc = validate_scenario(doc, base_dir=PATH.parent)
    return Engine(sc).run()


def test_baseline_reads_the_delayed_soc() -> None:
    """dt = 0.1 s, delay 0.2 s = 2 steps: the strategy at step k reads the SoC committed at step
    k - 3 (last committed row k - 1, then 2 steps of delay; the first sample is held)."""
    out = _run({"latency": [{"channels": ["unit.*.soc"], "kind": "delay", "delay_s": 0.2}]})
    ts = out.timeseries
    soc = ts.column("unit.battery_pack.soc")
    read = ts.column("supervisor.battery_soc")
    measured = ts.column("meas.unit.battery_pack.soc")
    soc_init = next(u for u in load_document(PATH)["units"] if u["name"] == "battery_pack")[
        "params"
    ]["soc_init"]
    assert read[0] == soc_init  # no sample yet: the raw (initial) value
    for k in range(3, len(soc)):
        assert read[k] == soc[k - 3]
    assert read[1] == read[2] == soc[0]  # first sample held until two more exist
    for k in range(2, len(soc)):  # meas.* logs the delayed value after the commit of step k
        assert measured[k] == soc[k - 2]


def test_no_rules_is_bit_identical_and_noise_is_seeded() -> None:
    plain = _run(None)
    empty = _run({})
    for name in plain.timeseries.names:
        np.testing.assert_array_equal(plain.timeseries.column(name), empty.timeseries.column(name))
    noisy = {"noise": [{"channels": ["unit.*.soc"], "sigma": 0.01}]}
    a, b = _run(noisy), _run(noisy)
    np.testing.assert_array_equal(
        a.timeseries.column("supervisor.battery_soc"), b.timeseries.column("supervisor.battery_soc")
    )
    diff = (
        a.timeseries.column("supervisor.battery_soc")[1:]
        - plain.timeseries.column("supervisor.battery_soc")[1:]
    )
    assert np.all(diff != 0.0)  # every EEMS run sees a fresh noise sample
