"""Integration tests for the full merge conflict prediction pipeline.

Wires ``MergePredictor`` to a real temp git repository with two diverging
branches and a mocked AI provider. Exercises the CLI wrapper too.
"""

from __future__ import annotations

import json
from pathlib import Path

import pygit2
import pytest
from typer.testing import CliRunner

from vcaias.ai.registry import ProviderRegistry
from vcaias.cli.app import app
from vcaias.core.merge_predictor import MergePredictor, RiskLevel
from vcaias.git.repository import VcaiasRepo

runner = CliRunner()


def _current_default_branch(repo: VcaiasRepo) -> str:
    branches = repo.branches()
    if "master" in branches:
        return "master"
    if "main" in branches:
        return "main"
    return repo.head_branch_name or "HEAD"


# ---------------------------------------------------------------------------
# Full-pipeline tests (using MergePredictor directly)
# ---------------------------------------------------------------------------


class TestMergePredictionPipeline:
    @pytest.mark.asyncio
    async def test_end_to_end_clean_merge(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.write_and_commit("a.py", "def a():\n    return 1\n", "main")
        branch_builder.checkout("feature")
        branch_builder.write_and_commit("b.py", "def b():\n    return 2\n", "feat")

        source = _current_default_branch(repo)
        predictor = MergePredictor(repo, registry=None, enable_semantic=False)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source
        )

        assert prediction.risk_level == RiskLevel.LOW
        assert prediction.is_clean
        assert prediction.divergence.overlapping_files == set()

    @pytest.mark.asyncio
    async def test_end_to_end_with_textual_and_ai(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)

        # Seed both files at base so both branches share them
        branch_builder.write_and_commit(
            "mod.py",
            "def foo():\n    return 1\n\n\ndef bar():\n    return 2\n",
            "seed mod.py",
        )
        seed = branch_builder.write_and_commit(
            "util.py",
            "A = 1\nB = 2\nC = 3\nD = 4\nE = 5\nF = 6\nG = 7\n",
            "seed util.py",
        )
        branch_builder.create_branch("feature", at=seed)

        # Main creates a textual conflict on mod.py and edits the top of util.py
        branch_builder.write_and_commit(
            "mod.py",
            "def foo():\n    return 10\n\n\ndef bar():\n    return 2\n",
            "main edits foo",
        )
        branch_builder.write_and_commit(
            "util.py",
            "A = 100\nB = 2\nC = 3\nD = 4\nE = 5\nF = 6\nG = 7\n",
            "main edits top of util",
        )

        branch_builder.checkout("feature")
        branch_builder.write_and_commit(
            "mod.py",
            "def foo():\n    return 99\n\n\ndef bar():\n    return 2\n",
            "feature edits foo",
        )
        # Feature edits the BOTTOM of util.py -- no textual conflict with main
        branch_builder.write_and_commit(
            "util.py",
            "A = 1\nB = 2\nC = 3\nD = 4\nE = 5\nF = 6\nG = 700\n",
            "feature edits bottom of util",
        )

        # AI reports an additional semantic concern at CRITICAL on util.py
        ai_payload = json.dumps(
            {
                "semantic_risks": [
                    {
                        "file_path": "util.py",
                        "description": "Appended constant D but callers import from util -- may change downstream defaults",
                        "severity": "CRITICAL",
                        "resolution_suggestion": "Audit callers and pick one source of truth",
                    }
                ],
                "overall_risk": "CRITICAL",
                "summary": "Risky cross-branch constant drift",
            }
        )
        from tests.conftest import MockProvider

        provider = MockProvider("mock", response_content=ai_payload)
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        source = _current_default_branch(repo)
        predictor = MergePredictor(repo, registry=registry, enable_semantic=True)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source
        )

        assert prediction.risk_level == RiskLevel.CRITICAL
        assert prediction.textual_conflicts  # mod.py conflicts
        assert any(
            r.severity == RiskLevel.CRITICAL for r in prediction.semantic_risks
        )
        assert provider.call_count == 1

    @pytest.mark.asyncio
    async def test_fast_forward_is_clean(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.checkout("feature")
        branch_builder.write_and_commit(
            "extra.py", "def extra():\n    return 0\n", "feature-only"
        )

        source = _current_default_branch(repo)
        predictor = MergePredictor(repo, registry=None, enable_semantic=False)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source
        )

        assert prediction.simulation.fast_forward
        assert prediction.risk_level == RiskLevel.LOW
        assert "fast-forward" in prediction.summary.lower()


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------


class TestMergeCLI:
    def test_merge_help(self) -> None:
        result = runner.invoke(app, ["merge", "--help"])
        assert result.exit_code == 0
        assert "conflict" in result.output.lower() or "merge" in result.output.lower()

    def test_predict_missing_branch(
        self, tmp_git_repo: pygit2.Repository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(Path(tmp_git_repo.workdir))
        result = runner.invoke(app, ["merge", "--predict"])
        assert result.exit_code != 0

    def test_predict_clean_branches(
        self,
        tmp_git_repo: pygit2.Repository,
        branch_builder,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        initial = str(tmp_git_repo.head.target)
        default = "master" if "master" in [b for b in tmp_git_repo.branches] else "main"
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.write_and_commit("m.py", "print(1)\n", "main only")
        branch_builder.checkout("feature")
        branch_builder.write_and_commit("f.py", "print(2)\n", "feature only")
        # Return to the default branch so merging `feature` into it is meaningful
        branch_builder.checkout(default)

        monkeypatch.chdir(Path(tmp_git_repo.workdir))
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
        monkeypatch.setenv("OPENAI_API_KEY", "")

        result = runner.invoke(app, ["merge", "--predict", "feature"])
        # Clean merge -> exit 0, no conflicts reported
        assert result.exit_code == 0
        assert "low" in result.output.lower() or "no conflicts" in result.output.lower()
