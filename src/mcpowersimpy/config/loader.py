from pathlib import Path
import yaml

from mcpowersimpy.config.models import Scenario


def load_scenario(path: Path) -> Scenario:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Scenario.model_validate(data or {})
