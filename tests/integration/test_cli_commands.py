"""Integration tests for CLI commands."""

from __future__ import annotations

import os
from pathlib import Path

import pygit2
import pytest
from typer.testing import CliRunner

from vcaias.cli.app import app

runner = CliRunner()


class TestCLIBasics:
    def test_help_output(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "VCAIAS" in result.output or "vcaias" in result.output

    def test_version_flag(self) -> None:
        result = runner.invoke(app, ["--version"])
        assert result.exit_code == 0

    def test_config_show(self) -> None:
        result = runner.invoke(app, ["config", "--show"])
        assert result.exit_code == 0
        assert "ai" in result.output

    def test_config_get_existing_key(self) -> None:
        result = runner.invoke(app, ["config", "--get", "ai.enabled"])
        assert result.exit_code == 0

    def test_scan_no_repo(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # Outside a git repo, scan exits with GitError (128)
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(app, ["scan"])
        assert result.exit_code == 128

    def test_scan_in_repo(
        self, tmp_git_repo: pygit2.Repository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workdir = Path(tmp_git_repo.workdir)
        monkeypatch.chdir(workdir)
        # No staged changes and no staged flag -> falls through to full scan
        result = runner.invoke(app, ["scan", "--skip-ai"])
        assert result.exit_code == 0

    def test_docs_no_repo(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # Outside a git repo, docs exits with GitError (128)
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(app, ["docs"])
        assert result.exit_code == 128

    def test_docs_help(self) -> None:
        result = runner.invoke(app, ["docs", "--help"])
        assert result.exit_code == 0
        assert "documentation" in result.output.lower()


class TestCommitCommand:
    def test_commit_help(self) -> None:
        result = runner.invoke(app, ["commit", "--help"])
        assert result.exit_code == 0
        assert "pre-commit" in result.output.lower() or "commit" in result.output.lower()

    def test_commit_no_staged_changes(
        self, tmp_git_repo: pygit2.Repository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workdir = Path(tmp_git_repo.workdir)
        monkeypatch.chdir(workdir)
        result = runner.invoke(app, ["commit", "-m", "test"])
        # With no staged changes, we exit non-zero with a warning
        assert result.exit_code == 1
        assert "no staged" in result.output.lower() or "no staged" in result.stdout.lower()
