"""Tests for configuration loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from vcaias.config.loader import _deep_merge, load_config
from vcaias.config.schema import VcaiasConfig


class TestDeepMerge:
    def test_simple_override(self) -> None:
        base = {"a": 1, "b": 2}
        override = {"b": 3}
        assert _deep_merge(base, override) == {"a": 1, "b": 3}

    def test_nested_merge(self) -> None:
        base = {"a": {"x": 1, "y": 2}, "b": 3}
        override = {"a": {"y": 99, "z": 100}}
        result = _deep_merge(base, override)
        assert result == {"a": {"x": 1, "y": 99, "z": 100}, "b": 3}

    def test_does_not_mutate_base(self) -> None:
        base = {"a": 1}
        override = {"a": 2}
        _deep_merge(base, override)
        assert base == {"a": 1}


class TestLoadConfig:
    def test_default_config(self) -> None:
        config = load_config()
        assert isinstance(config, VcaiasConfig)
        assert config.ai.enabled is True
        assert config.ai.primary_provider == "anthropic"

    def test_load_from_file(self, sample_configs_dir: Path) -> None:
        config = load_config(config_path=sample_configs_dir / "basic.yml")
        assert config.ai.enabled is True
        assert config.ai.timeout_seconds == 5

    def test_load_minimal_disables_features(self, sample_configs_dir: Path) -> None:
        config = load_config(config_path=sample_configs_dir / "minimal.yml")
        assert config.ai.enabled is False
        assert config.security.enabled is False

    def test_nonexistent_config_uses_defaults(self, tmp_path: Path) -> None:
        config = load_config(config_path=tmp_path / "nonexistent.yml")
        assert isinstance(config, VcaiasConfig)
        assert config.ai.enabled is True


class TestConfigSchema:
    def test_default_construction(self) -> None:
        config = VcaiasConfig()
        assert config.ai.primary_provider == "anthropic"
        assert config.security.block_on_critical is True
        assert config.merge.divergence_alert_days == 7
        assert config.docs.enabled is True
        assert config.docs.max_questions == 3

    def test_serialization_roundtrip(self) -> None:
        config = VcaiasConfig()
        data = config.model_dump()
        restored = VcaiasConfig.model_validate(data)
        assert config == restored
