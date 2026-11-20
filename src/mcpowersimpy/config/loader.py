from pathlib import Path

import yaml

from mcpowersimpy.config.models import Scenario


def load_scenario(path: Path) -> Scenario:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    scenario = Scenario.model_validate(data or {})
    scenario._base_dir = path.parent
    return scenario