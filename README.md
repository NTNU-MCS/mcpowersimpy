# mcpowersimpy
mcpowersimpy is a transparent Python-based medium fidelity system-level simulator of hybrid ship power systems

## Quick start
```bash
python -m venv .venv
source .venv/bin/activate   # (Windows: .venv\Scripts\activate)
pip install -e ".[dev]"
pytest -q
mcpowersimpy-run scenarios/energy_house.yaml --out outputs/run1
