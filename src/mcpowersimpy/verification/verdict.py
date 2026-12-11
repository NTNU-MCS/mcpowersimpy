"""Verdict per D4.2 Ch. 8 "verified" item for one run (WP8; ``docs/modules/verification.md``).

Verdicts: ``PASS``, ``FAIL``, ``PASS (flagged)`` (passes, with a stated limitation) and ``N/A``
(not applicable, with the reason). A run is verified when no item is ``FAIL``.

| Item | Basis |
|---|---|
| 1 Sequences | no PMS alarm or timeout beyond the declared counts, no rejected command or role rejection |
| 2 Conservation | bus residual <= 1e-3 pu, unit losses >= 0, terminal and SoC-basis energy closure |
| 3 Limits | SoC window, DC links within tolerance, unserved and curtailed energy zero or as declared |
| 4 Loss maps | stage efficiency in (0, 1] at every step; each loss-model source against the fit evidence (+-0.3 % absolute; proxies and synthetic data N/A) |
| 5 Numerics | finite channels, solver converged; time-step sensitivity from the dt study (by scenario fingerprint) |
| 6 KPI targets | N/A without an EEMS; with a rule-based EEMS: target assessed with optimised strategies in T4.4 |

Declared outcomes come from the scenario's ``verification`` block (``VerificationSpec``).
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

from mcpowersimpy.config.schema import VerificationSpec
from mcpowersimpy.verification import evidence as ev
from mcpowersimpy.verification.checks import CLOSURE_TOL, verify_run

RULE_BASED = (
    "RuleBasedPmsEems",
    "AverageFuelStrategicLoadingPms",
    "SocChargePlan",
    "GensetPeakShaving",
)
ITEM_TITLES = {
    "1": "Sequences",
    "2": "Conservation",
    "3": "Limits",
    "4": "Loss maps",
    "5": "Numerics",
    "6": "KPI targets",
}
EEMS_EVIDENCE = "docs/verification/wp8_generic_eems.md"


def fingerprint(shas: list[str]) -> str:
    """Fingerprint of a scenario chain: SHA-256 over the LF SHA-256 of its files, top first."""
    return hashlib.sha256("\n".join(shas).encode()).hexdigest()


def chain_fingerprint(path: Path | str) -> str:
    from mcpowersimpy.config.overlay import document_chain
    from mcpowersimpy.io.run_record import text_sha256

    return fingerprint([text_sha256(p) for p in document_chain(path)])


def _item(verdict: str, reasons: list[str], **details: Any) -> dict[str, Any]:
    return {"verdict": verdict, "reasons": reasons, **details}


def _loss_maps(scenario: Any, outputs: Any, eta_problems: list[str], evidence: dict) -> dict:
    summary = outputs.summary
    units = ev.loss_map_sources(
        scenario, summary.get("provenance") or [], summary["unit_info"], evidence
    )
    per_unit: dict[str, dict[str, Any]] = {}
    for name, sources in units.items():
        vs = {s["verdict"] for s in sources}
        verdict = (
            "FAIL"
            if "FAIL" in vs
            else "PASS"
            if vs == {"PASS"}
            else "N/A"
            if vs == {"N/A"}
            else "PASS (flagged)"
        )
        flags = sorted({f for s in sources for f in s.get("flags", [])})
        per_unit[name] = {"verdict": verdict, "flags": flags, "sources": sources}
    if eta_problems or any(u["verdict"] == "FAIL" for u in per_unit.values()):
        bad = [n for n, u in per_unit.items() if u["verdict"] == "FAIL"]
        return _item(
            "FAIL", eta_problems + [f"outside the fit tolerance: {bad}"] * bool(bad), units=per_unit
        )
    passed = [n for n, u in per_unit.items() if u["verdict"] == "PASS"]
    na = {n: u for n, u in per_unit.items() if u["verdict"] in ("N/A", "PASS (flagged)")}
    scaled = sorted(n for n, u in per_unit.items() if "scaled" in u["flags"])
    reasons = ["stage efficiencies in (0, 1] at every step"]
    if scaled:
        reasons.append(f"per-unit curves scaled to the unit rating: {scaled}")
    for n, u in na.items():
        why = "; ".join(sorted({s["reason"] for s in u["sources"] if s["verdict"] == "N/A"}))
        reasons.append(f"{n}: N/A ({why})")
    if (
        not per_unit
        or not passed
        and not any(u["verdict"] == "PASS (flagged)" for u in per_unit.values())
    ):
        verdict = "N/A"
    elif na:
        verdict = "PASS (flagged)"
    else:
        verdict = "PASS"
    return _item(verdict, reasons, units=per_unit)


def _numerics(problems: list[str], dt_record: dict[str, Any] | None) -> dict[str, Any]:
    if problems:
        return _item("FAIL", problems)
    base = "all channels finite, solver converged at every step"
    if dt_record is None:
        return _item(
            "PASS (flagged)", [base, "time-step sensitivity not assessed (not in the dt study)"]
        )
    v = dt_record.get("verdict", "N/A")
    reasons = [base, f"dt study: {v} ({dt_record.get('summary', '')})"]
    if v == "FAIL":
        return _item("FAIL", reasons, dt=dt_record.get("summary"))
    return _item("PASS" if v == "PASS" else "PASS (flagged)", reasons, dt=dt_record.get("summary"))


def _kpi_targets(scenario: Any) -> dict[str, Any]:
    sup = scenario.supervisor
    if sup is None:
        return _item("N/A", ["no EEMS in the scenario"])
    if sup.type in RULE_BASED:
        return _item(
            "N/A",
            [
                f"rule-based EEMS ({sup.type}): the D4.2 targets (10 to 20 % energy-efficiency "
                "gain, 5 to 10 % lifetime improvement) are assessed with optimised strategies in "
                f"T4.4; evidence-based statement: {EEMS_EVIDENCE}",
            ],
        )
    return _item(
        "N/A",
        [f"EEMS {sup.type}: assess the targets by paired runs (`mcpowersimpy compare`)"],
    )


def verify(
    scenario: Any,
    outputs: Any,
    *,
    fingerprint_sha: str | None = None,
    evidence_paths: list[Path] | None = None,
    dt_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Verdicts of items 1 to 6 (module docstring) and the numbers behind them."""
    d = scenario.verification or VerificationSpec()
    problems, rep = verify_run(
        scenario,
        outputs,
        expected_timeouts=d.expected_timeouts,
        expected_alarms=d.expected_alarms,
        check_unserved=d.expected_unserved_kwh is None,
        check_curtailed=d.expected_curtailed_kwh is None,
    )
    items = rep.pop("items")
    for key, declared in (
        ("e_unserved_kwh", d.expected_unserved_kwh),
        ("e_curtailed_kwh", d.expected_curtailed_kwh),
    ):
        if declared is not None and not math.isclose(
            rep[key], declared, rel_tol=d.rel_tol, abs_tol=1e-9
        ):
            items[3].append(f"{key} {rep[key]:.9g} differs from the declared {declared:.9g}")
    evidence = ev.load_evidence(
        evidence_paths if evidence_paths is not None else ev.default_evidence_paths()
    )
    dt_record = ev.find_dt_record(
        dt_paths if dt_paths is not None else ev.default_dt_paths(), fingerprint_sha
    )
    soc = rep["soc_basis"]
    out_items = {
        "1": _item(
            "FAIL" if items[1] else "PASS",
            items[1]
            or [
                f"alarms {rep['pms_alarms']}, timeouts {rep['pms_timeouts']} (declared {d.expected_alarms}, {d.expected_timeouts}); no rejected command"
            ],
        ),
        "2": _item(
            "FAIL" if items[2] else "PASS",
            items[2]
            or [
                f"max bus residual {outputs.summary['kpis'].get('max_abs_bus_residual_pu', 0.0):.3g} pu <= 1e-3; "
                f"terminal closure {rep['closure_rel']:.3g}; SoC-basis rest {soc['rest_rel']:.3g} (tolerance {CLOSURE_TOL:g})"
            ],
            closure_rel=rep["closure_rel"],
            soc_basis=soc,
        ),
        "3": _item(
            "FAIL" if items[3] else "PASS",
            items[3]
            or [
                f"SoC windows held {rep.get('soc', {})}; unserved {rep['e_unserved_kwh']:.4g} kWh, "
                f"curtailed {rep['e_curtailed_kwh']:.4g} kWh"
                + (f" (declared: {d.note})" if d.note else "")
            ],
        ),
        "4": _loss_maps(scenario, outputs, items[4], evidence),
        "5": _numerics(items[5], dt_record),
        "6": _kpi_targets(scenario),
    }
    return {
        "scenario": scenario.meta.name,
        "fingerprint": fingerprint_sha,
        "verified": all(i["verdict"] != "FAIL" for i in out_items.values()),
        "items": out_items,
        "numbers": {
            k: rep[k]
            for k in (
                "e_src_kwh",
                "e_load_kwh",
                "e_conv_loss_kwh",
                "e_unserved_kwh",
                "e_curtailed_kwh",
                "closure_rel",
                "stage_eta_range",
                "standby_kwh",
            )
        },
    }


def render_markdown(res: dict[str, Any]) -> str:
    lines = [
        f"# Verification (D4.2 Ch. 8): {res['scenario']}",
        "",
        f"Verified: **{'yes' if res['verified'] else 'no'}**"
        + (
            f" (scenario fingerprint `{res['fingerprint'][:12]}`)" if res.get("fingerprint") else ""
        ),
        "",
        "| Item | Verdict | Basis |",
        "|---|---|---|",
    ]
    for k, it in res["items"].items():
        basis = "; ".join(it["reasons"]).replace("|", "/")
        lines.append(f"| {k} {ITEM_TITLES[k]} | {it['verdict']} | {basis} |")
    units = res["items"]["4"].get("units") or {}
    if units:
        lines += [
            "",
            "Loss maps per unit:",
            "",
            "| Unit | Verdict | Flags | Sources |",
            "|---|---|---|---|",
        ]
        for n, u in units.items():
            src = "; ".join(
                f"{s['source']}: {s['verdict']} ({s['reason']})" for s in u["sources"]
            ).replace("|", "/")
            lines.append(f"| {n} | {u['verdict']} | {', '.join(u['flags'])} | {src} |")
    return "\n".join(lines) + "\n"
