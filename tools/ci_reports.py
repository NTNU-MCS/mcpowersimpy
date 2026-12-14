"""Regenerate the KPI reports of the curated examples and templates (WP8; D4.2 Conclusion:
"continuous-integration recipes that regenerate KPI reports").

    python tools/ci_reports.py [--out outputs/ci_reports] [--jobs 2] [--page FILE] [--only NAME ...]

Wrapper of ``mcpowersimpy reports`` (``mcpowersimpy.reporting.batch``) on the examples and
templates of the package (``@mcpowersimpy/examples``, ``@mcpowersimpy/templates``). Used by
``.github/workflows/kpi-reports.yml``.
"""

from __future__ import annotations

import sys

from mcpowersimpy.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["reports", *sys.argv[1:]]))
