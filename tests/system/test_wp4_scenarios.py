"""WP4 generic scenarios: run checks and hand-calculated values."""

from __future__ import annotations

import numpy as np
import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory

SUBSYSTEMS = GENERIC_SCENARIOS / "subsystems"
CLIP_TOL_W = 1.0e-3  # 0.1 * slack_tol_pu (1e-8) * S_base (1 MVA)


def col(out, name: str) -> np.ndarray:
    return out.timeseries.column(name)


def test_circulation_loop_clips_the_dab_at_the_afe_limit() -> None:
    """DAB reference 1 MW into LVDC (20 to 29 s) exceeds the AFE limit of 0.8 MW at MVDC: the
    DAB is clipped to 0.98 * 0.8 MW = 784 kW (216 kW clipped); 400 kW passes unclipped."""
    _, out = run_in_memory(SUBSYSTEMS / "circulation_loop.yaml")
    assert run_clean_problems(out) == []
    kpis = out.summary["kpis"]
    assert kpis["total_unserved_energy_kwh"] == 0.0
    assert kpis["total_curtailed_energy_kwh"] < 1e-9
    lv = col(out, "unit.dab.lv.P_W")
    clipped = col(out, "unit.dab.P_clipped_W")
    afe = col(out, "unit.afe.dc.P_W")
    assert lv[10:20] == pytest.approx(-400.0e3, abs=CLIP_TOL_W)
    assert clipped[10:20] == pytest.approx(0.0, abs=CLIP_TOL_W)
    assert lv[20:30] == pytest.approx(-784.0e3, abs=CLIP_TOL_W)
    assert afe[20:30] == pytest.approx(-800.0e3, abs=CLIP_TOL_W)
    assert clipped[20:30] == pytest.approx(216.0e3, abs=CLIP_TOL_W)
    assert col(out, "unit.dab.flag_limiting")[20:30] == pytest.approx(1.0)
    assert lv[30:] == pytest.approx(-400.0e3, abs=CLIP_TOL_W)
    # Clipped energy: 216 kW for 10 s.
    assert kpis["total_clipped_energy_kwh"] == pytest.approx(216.0 * 10.0 / 3600.0, rel=1e-6)
