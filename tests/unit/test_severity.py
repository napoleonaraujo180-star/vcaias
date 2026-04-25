"""Tests for error hierarchy and utility modules."""

from __future__ import annotations

import pytest

from vcaias.utils.errors import (
    AIProviderError,
    AnalysisError,
    ConfigError,
    GitError,
    SecurityBlockError,
    VcaiasError,
)
from vcaias.utils.hashing import content_hash


class TestErrorHierarchy:
    def test_base_error(self) -> None:
        err = VcaiasError("test error")
        assert str(err) == "test error"
        assert err.exit_code == 1

    def test_git_error(self) -> None:
        err = GitError("not a repository")
        assert "Git error" in str(err)
        assert err.exit_code == 128

    def test_ai_provider_error(self) -> None:
        err = AIProviderError("timeout", provider="anthropic")
        assert "anthropic" in str(err)
        assert err.provider == "anthropic"
        assert err.exit_code == 2

    def test_config_error(self) -> None:
        err = ConfigError("invalid yaml")
        assert "Configuration error" in str(err)
        assert err.exit_code == 3

    def test_analysis_error(self) -> None:
        err = AnalysisError("parse failed")
        assert err.exit_code == 4

    def test_security_block_error(self) -> None:
        err = SecurityBlockError("critical vulns found", findings_count=3)
        assert err.findings_count == 3
        assert err.exit_code == 5

    def test_all_errors_are_vcaias_error(self) -> None:
        errors = [
            GitError("x"),
            AIProviderError("x"),
            ConfigError("x"),
            AnalysisError("x"),
            SecurityBlockError("x"),
        ]
        for err in errors:
            assert isinstance(err, VcaiasError)


class TestHashing:
    def test_content_hash_deterministic(self) -> None:
        data = b"hello world"
        assert content_hash(data) == content_hash(data)

    def test_content_hash_different_for_different_input(self) -> None:
        assert content_hash(b"hello") != content_hash(b"world")

    def test_content_hash_is_hex_string(self) -> None:
        h = content_hash(b"test")
        assert len(h) == 64  # SHA-256 produces 64 hex chars
        assert all(c in "0123456789abcdef" for c in h)
