"""Generate the sampled efficiency tables and quadratic loss fits from Ghimire et al. (2022),
Table VIII (coefficients in share/data/generic/efficiency/ghimire2022_table8_models.csv).

    python tools/gen_ghimire2022.py

Writes share/data/generic/<group>/ghimire2022_<component>_eta_vs_load.csv (load_pu 0.05..1.0, eta;
held at the 5 % value below 0.05 by the end hold of the pwl curves) and
share/data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv.
"""

from __future__ import annotations

from pathlib import Path

from mcpowersimpy.reporting.ghimire2022 import LOAD_GRID_PCT, fit_component, load_models

ROOT = Path(__file__).resolve().parents[1]
G = ROOT / "src" / "mcpowersimpy" / "share" / "src" / "mcpowersimpy" / "share" / "data" / "generic"


def main() -> None:
    rows = [
        "component,group,a0_pu,a1,a2_pu,max_abs_error_pct_5pct_grid,"
        "max_abs_error_pct_1pct_grid,passes_0p3pct"
    ]
    for m in load_models(G / "efficiency" / "ghimire2022_table8_models.csv"):
        eta = m.eta_pct(LOAD_GRID_PCT) / 100.0
        lines = ["load_pu,eta"] + [
            f"{x / 100:.2f},{e:.6f}" for x, e in zip(LOAD_GRID_PCT, eta, strict=True)
        ]
        out = G / m.group / f"ghimire2022_{m.component}_eta_vs_load.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cf = fit_component(m)
        f = cf.fit
        rows.append(
            f"{m.component},{m.group},{f.a0:.6g},{f.a1:.6g},{f.a2:.6g},"
            f"{100 * f.max_abs_error:.4f},{100 * cf.max_abs_error_fine:.4f},"
            f"{'yes' if cf.passes else 'no'}"
        )
        print(rows[-1])
    (G / "efficiency" / "ghimire2022_quadratic_loss_fits.csv").write_text(
        "\n".join(rows) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
