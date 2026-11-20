"""Balancing-set sharing rules (priority and static droop) against hand calculations."""

from __future__ import annotations

import math

import pytest

from mcpowersimpy.core.solver import share_droop, share_priority

INF = math.inf


@pytest.mark.parametrize(
    ("x", "expected"),
    [
        (50.0, [50.0, 0.0]),  # first unit only
        (150.0, [100.0, 50.0]),  # first full, second carries the rest
        (500.0, [100.0, 200.0]),  # both full (remainder is the solver's slack)
        (-30.0, [-20.0, -10.0]),  # absorb in the same order
        (0.0, [0.0, 0.0]),
    ],
)
def test_priority_sharing(x: float, expected: list[float]) -> None:
    assert share_priority(x, [-20.0, -50.0], [100.0, 200.0]) == pytest.approx(expected)


def test_priority_sharing_starts_at_clipped_zero() -> None:
    # Unit 1 must deliver at least 10 (lo = 10): it starts there; unit 2 starts at 0.
    assert share_priority(5.0, [10.0, -INF], [100.0, INF]) == pytest.approx([10.0, -5.0])


@pytest.mark.parametrize(
    ("x", "p0", "k", "lo", "hi", "expected"),
    [
        # Equal p0, k ratio 1:2 -> shares 1:2.
        (90.0, [0.0, 0.0], [1.0, 2.0], [-INF, -INF], [INF, INF], [30.0, 60.0]),
        # Offset p0: delta = (90 - 10) / 3.
        (90.0, [10.0, 0.0], [1.0, 2.0], [-INF, -INF], [INF, INF], [10 + 80 / 3, 160 / 3]),
        # Unit 2 saturates at 40, unit 1 takes the rest.
        (90.0, [0.0, 0.0], [1.0, 2.0], [-INF, -INF], [INF, 40.0], [50.0, 40.0]),
        # Both saturate: return the limits.
        (500.0, [0.0, 0.0], [1.0, 2.0], [0.0, 0.0], [100.0, 40.0], [100.0, 40.0]),
        (-5.0, [0.0, 0.0], [1.0, 2.0], [0.0, 0.0], [100.0, 40.0], [0.0, 0.0]),
        # Absorbing direction with a lower limit on unit 1.
        (-90.0, [0.0, 0.0], [1.0, 2.0], [-10.0, -INF], [INF, INF], [-10.0, -80.0]),
    ],
)
def test_droop_sharing(x, p0, k, lo, hi, expected) -> None:
    out = share_droop(x, p0, k, lo, hi)
    assert out == pytest.approx(expected, rel=1e-12, abs=1e-12)
    if math.fsum(lo) < x < math.fsum(hi):
        assert math.fsum(out) == pytest.approx(x, rel=1e-12)


def test_droop_sharing_is_continuous_across_a_breakpoint() -> None:
    lo, hi = [-INF, -INF], [INF, 40.0]
    below = share_droop(60.0 - 1e-9, [0.0, 0.0], [1.0, 2.0], lo, hi)
    above = share_droop(60.0 + 1e-9, [0.0, 0.0], [1.0, 2.0], lo, hi)
    assert below == pytest.approx(above, abs=1e-6)
