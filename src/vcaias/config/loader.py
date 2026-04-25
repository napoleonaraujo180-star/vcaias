"""Three-tier configuration loader: project > user > global defaults."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from vcaias.config.defaults import DEFAULTS
from vcaias.config.schema import VcaiasConfig
from vcaias.utils.errors import ConfigError
from vcaias.utils.logging import get_logger

logger = get_logger("config")

PROJECT_CONFIG_NAME = ".vcaias.yml"
USER_CONFIG_DIR_UNIX = "~/.config/vcaias"
USER_CONFIG_DIR_WIN = "APPDATA"


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base, returning a new dict."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _find_project_config(start_dir: Path | None = None) -> Path | None:
    """Walk up from start_dir looking for .vcaias.yml."""
    current = start_dir or Path.cwd()
    for directory in [current, *current.parents]:
        config_path = directory / PROJECT_CONFIG_NAME
        if config_path.is_file():
            return config_path
    return None


def _get_user_config_path() -> Path:
    """Return the user-level config file path (platform-aware)."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path.home() / ".config"
    return base / "vcaias" / "config.yml"


def _load_yaml_file(path: Path) -> dict[str, Any]:
    """Load a YAML file and return its contents as a dict."""
    yaml = YAML()
    yaml.preserve_quotes = True
    try:
        with open(path) as f:
            data = yaml.load(f)
        return dict(data) if data else {}
    except Exception as e:
        raise ConfigError(f"Failed to load config from {path}: {e}") from e


def load_config(
    project_dir: Path | None = None,
    config_path: Path | None = None,
) -> VcaiasConfig:
    """Load VCAIAS configuration with three-tier resolution.

    Priority (highest to lowest):
    1. Project-level (.vcaias.yml in repo root)
    2. User-level (~/.config/vcaias/config.yml)
    3. Built-in defaults
    """
    merged = DEFAULTS.copy()

    # Layer 1: User-level config
    user_config_path = _get_user_config_path()
    if user_config_path.is_file():
        logger.debug("Loading user config from %s", user_config_path)
        user_data = _load_yaml_file(user_config_path)
        merged = _deep_merge(merged, user_data)

    # Layer 2: Project-level config (highest priority)
    if config_path and config_path.is_file():
        project_config = config_path
    else:
        project_config = _find_project_config(project_dir)

    if project_config:
        logger.debug("Loading project config from %s", project_config)
        project_data = _load_yaml_file(project_config)
        merged = _deep_merge(merged, project_data)

    # Remove the top-level 'vcaias' wrapper key if present
    if "vcaias" in merged:
        merged.pop("vcaias")

    try:
        return VcaiasConfig.model_validate(merged)
    except Exception as e:
        raise ConfigError(f"Invalid configuration: {e}") from e
