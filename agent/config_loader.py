"""YAML configuration loader for rules, template, contract types, and clause library."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def load_yaml(filename: str, config_dir: Path | None = None) -> dict[str, Any]:
    """Load a YAML file from the config directory."""
    base = config_dir or DEFAULT_CONFIG_DIR
    path = base / filename
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping at top level of {path}")
    return data


def load_all_configs(config_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load all four product configuration files."""
    return {
        "contract_types": load_yaml("contract_types.yaml", config_dir),
        "playbook": load_yaml("playbook.yaml", config_dir),
        "clause_library": load_yaml("clause_library.yaml", config_dir),
        "nda_template": load_yaml("nda_template.yaml", config_dir),
    }
