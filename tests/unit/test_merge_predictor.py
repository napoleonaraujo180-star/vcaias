"""Unit tests for ``vcaias.core.merge_predictor``.

These exercise the in-process prediction logic: risk level combination,
structural detection, AI result merging. Integration tests hit the full
pipeline end-to-end against a temp repository.
"""

from __future__ import annotations

import datetime
import json

import pygit2
import pytest

from vcaias.ai.registry import ProviderRegistry
from vcaias.core.merge_predictor import (
    MergePredictor,
    RiskLevel,
    SemanticRisk,
    _merge_risks,
    _overlapping_function_names,
    _truncate,
)
from vcaias.analysis.tree_sitter_parser import FunctionNode
from vcaias.git.branches import compute_merge_base, resolve_branch
from vcaias.git.repository import VcaiasRepo


class TestRiskLevel:
    def test_ordering(self) -> None:
        assert RiskLevel.CRITICAL > RiskLevel.HIGH
        assert RiskLevel.HIGH > RiskLevel.MEDIUM
        assert RiskLevel.MEDIUM > RiskLevel.LOW
        assert RiskLevel.LOW >= RiskLevel.LOW


class TestHelpers:
    def test_overlapping_function_names(self) -> None:
        ours = [
            FunctionNode(name="foo", start_line=1, end_line=5),
            FunctionNode(name="bar", start_line=6, end_line=10),
            FunctionNode(name="<anonymous>", start_line=11, end_line=12),
        ]
        theirs = [
            FunctionNode(name="foo", start_line=1, end_line=5),
            FunctionNode(name="baz", start_line=6, end_line=10),
        ]
        assert _overlapping_function_names(ours, theirs) == {"foo"}

    def test_overlapping_ignores_anonymous(self) -> None:
        ours = [FunctionNode(name="<anonymous>", start_line=1, end_line=5)]
        theirs = [FunctionNode(name="<anonymous>", start_line=1, end_line=5)]
        assert _overlapping_function_names(ours, theirs) == set()

    def test_truncate_short(self) -> None:
        assert _truncate("hi", 100) == "hi"

    def test_truncate_long(self) -> None:
        text = "x" * 1000
        truncated = _truncate(text, 500)
        assert len(truncated) < 1000
        assert "truncated" in truncated

    def test_merge_risks_promotes_severity(self) -> None:
        structural = [
            SemanticRisk(
                file_path="a.py",
                description="struct",
                severity=RiskLevel.MEDIUM,
                source="structural",
            )
        ]
        ai = [
            SemanticRisk(
                file_path="a.py",
                description="ai-insight",
                severity=RiskLevel.HIGH,
                resolution_suggestion="rebase",
                source="ai:mock",
            )
        ]
        merged = _merge_risks(structural, ai)
        assert len(merged) == 1
        assert merged[0].severity == RiskLevel.HIGH
        assert "ai-insight" in merged[0].description
        assert "mock" in merged[0].source

    def test_merge_risks_keeps_disjoint_files(self) -> None:
        structural = [SemanticRisk(file_path="a.py", description="a", source="structural")]
        ai = [SemanticRisk(file_path="b.py", description="b", source="ai:mock")]
        merged = _merge_risks(structural, ai)
        assert {r.file_path for r in merged} == {"a.py", "b.py"}


# --- Predictor behaviour (no AI) --------------------------------------------


class TestMergePredictorNoAI:
    @pytest.mark.asyncio
    async def test_clean_merge_is_low_risk(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.write_and_commit("main.py", "print('main')\n", "main only")
        branch_builder.checkout("feature")
        branch_builder.write_and_commit("feature.py", "print('feat')\n", "feature only")

        source_name = "master" if "master" in repo.branches() else "main"
        predictor = MergePredictor(repo, registry=None, enable_semantic=False)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source_name
        )
        assert prediction.risk_level == RiskLevel.LOW
        assert not prediction.textual_conflicts
        assert prediction.is_clean

    @pytest.mark.asyncio
    async def test_textual_conflict_produces_high_risk(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.write_and_commit(
            "shared.py", "x = 1\n", "main changes shared"
        )
        branch_builder.checkout("feature")
        branch_builder.write_and_commit(
            "shared.py", "x = 2\n", "feature changes shared"
        )

        source_name = "master" if "master" in repo.branches() else "main"
        predictor = MergePredictor(repo, registry=None, enable_semantic=False)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source_name
        )
        assert prediction.risk_level >= RiskLevel.HIGH
        assert len(prediction.textual_conflicts) >= 1

    @pytest.mark.asyncio
    async def test_modify_delete_escalates_to_critical(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)

        with_file = branch_builder.write_and_commit(
            "doomed.py", "pass\n", "add doomed"
        )
        branch_builder.create_branch("feature", at=with_file)

        branch_builder.write_and_commit(
            "doomed.py", "pass  # still here\n", "main edits doomed"
        )
        branch_builder.checkout("feature")
        branch_builder.delete_and_commit("doomed.py", "feature deletes doomed")

        source_name = "master" if "master" in repo.branches() else "main"
        predictor = MergePredictor(repo, registry=None, enable_semantic=False)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source_name
        )
        assert prediction.risk_level == RiskLevel.CRITICAL

    @pytest.mark.asyncio
    async def test_old_divergence_bumps_risk_to_medium(
        self, tmp_git_repo: pygit2.Repository, branch_builder, monkeypatch
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.write_and_commit("main_only.py", "x = 1\n", "main only")
        branch_builder.checkout("feature")
        branch_builder.write_and_commit("feature_only.py", "y = 1\n", "feature only")

        # Force the reported divergence days above the threshold
        from vcaias.core import merge_predictor as mod

        real_analyze = mod.analyze_divergence

        def fake_analyze(repo_arg, source, target):
            div = real_analyze(repo_arg, source, target)
            object.__setattr__(
                div,
                "oldest_divergence",
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30),
            )
            return div

        monkeypatch.setattr(mod, "analyze_divergence", fake_analyze)

        source_name = "master" if "master" in repo.branches() else "main"
        predictor = MergePredictor(
            repo, registry=None, enable_semantic=False, divergence_alert_days=7
        )
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source_name
        )
        assert prediction.risk_level >= RiskLevel.MEDIUM


# --- Predictor with mock AI --------------------------------------------------


class TestMergePredictorWithAI:
    @pytest.mark.asyncio
    async def test_ai_risks_are_reported(
        self,
        tmp_git_repo: pygit2.Repository,
        branch_builder,
        mock_provider_factory,
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)

        # Seed a shared file at the base commit so both branches start with it
        with_file = branch_builder.write_and_commit(
            "mod.py",
            "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n\n\n"
            "def gamma():\n    return 3\n",
            "seed mod.py",
        )
        branch_builder.create_branch("feature", at=with_file)

        # Main edits alpha() only
        branch_builder.write_and_commit(
            "mod.py",
            "def alpha():\n    return 10\n\n\ndef beta():\n    return 2\n\n\n"
            "def gamma():\n    return 3\n",
            "main edits alpha",
        )
        branch_builder.checkout("feature")
        # Feature edits gamma() only (non-overlapping with main's edit)
        branch_builder.write_and_commit(
            "mod.py",
            "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n\n\n"
            "def gamma():\n    return 99\n",
            "feature edits gamma",
        )

        # Mock provider returns one semantic risk at HIGH
        provider_response = json.dumps(
            {
                "semantic_risks": [
                    {
                        "file_path": "mod.py",
                        "description": "beta() now returns 99 but callers expect 2",
                        "severity": "HIGH",
                        "resolution_suggestion": "Update callers or coordinate with feature owner",
                    }
                ],
                "overall_risk": "HIGH",
                "summary": "High risk due to changed return value",
            }
        )
        from tests.conftest import MockProvider

        provider = MockProvider(
            provider_name="mock", response_content=provider_response
        )
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        source_name = "master" if "master" in repo.branches() else "main"
        predictor = MergePredictor(repo, registry=registry, enable_semantic=True)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source_name
        )

        assert provider.call_count == 1
        assert any(r.severity == RiskLevel.HIGH for r in prediction.semantic_risks)
        assert prediction.risk_level >= RiskLevel.HIGH
        assert prediction.ai_provider_used == "mock"
        assert prediction.resolution_suggestions  # suggestions are populated

    @pytest.mark.asyncio
    async def test_ai_failure_falls_back_to_structural(
        self,
        tmp_git_repo: pygit2.Repository,
        branch_builder,
        mock_provider_factory,
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        branch_builder.write_and_commit("mod.py", "x = 1\n", "main touches mod")
        branch_builder.checkout("feature")
        branch_builder.write_and_commit("mod.py", "x = 2\n", "feature touches mod")

        provider = mock_provider_factory([], should_fail=True)
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        source_name = "master" if "master" in repo.branches() else "main"
        predictor = MergePredictor(repo, registry=registry, enable_semantic=True)
        prediction = await predictor.predict(
            target_branch="feature", source_branch=source_name
        )

        # Provider failed -> no ai_provider_used recorded, but structural
        # analysis + textual conflict (same line) should still produce risk.
        assert prediction.ai_provider_used is None
        # Both sides wrote a one-line file -> textual conflict -> >= HIGH
        assert prediction.risk_level >= RiskLevel.HIGH
