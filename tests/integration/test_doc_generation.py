"""Integration tests for the AI documentation generation pipeline.

Tests cover:
- New project detection (no README → generate README.md)
- New feature detection (new files with classes)
- Standalone generate and update modes
- AI failure graceful degradation (returns None)
- Post-commit trigger suppressed when auto_generate_on_commit=False
"""

from __future__ import annotations

import json
from pathlib import Path

import pygit2
import pytest

from vcaias.ai.base import AIResponse, TokenUsage
from vcaias.ai.registry import ProviderRegistry
from vcaias.config.schema import AIConfig, DocsConfig, VcaiasConfig
from vcaias.core.doc_generator import DocGenerator, DocTrigger
from vcaias.git.repository import VcaiasRepo
from vcaias.git.staging import StagedFile
from vcaias.utils.errors import AIProviderError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DOC_PAYLOAD = json.dumps(
    {
        "title": "My Project",
        "content": "# My Project\n\nA sample project.\n\n## Installation\n\n```bash\npip install myproject\n```\n",
        "sections": [
            {"heading": "Overview", "content": "A sample project."},
            {"heading": "Installation", "content": "```bash\npip install myproject\n```"},
        ],
        "questions": [
            {"question": "What does this project do?", "reason": "To improve the overview."}
        ],
    }
)

_FEATURE_PAYLOAD = json.dumps(
    {
        "title": "New Feature: Auth",
        "content": "## Auth Module\n\nHandles authentication.\n",
        "sections": [{"heading": "Auth Module", "content": "Handles authentication."}],
        "questions": [],
    }
)


def _make_config(
    *,
    ai_enabled: bool = True,
    docs_enabled: bool = True,
    auto_generate: bool = True,
    auto_commit: bool = False,
    ask_questions: bool = True,
    max_questions: int = 3,
) -> VcaiasConfig:
    return VcaiasConfig(
        ai=AIConfig(enabled=ai_enabled, timeout_seconds=5),
        docs=DocsConfig(
            enabled=docs_enabled,
            auto_generate_on_commit=auto_generate,
            auto_commit_docs=auto_commit,
            ask_context_questions=ask_questions,
            max_questions=max_questions,
        ),
    )


def _make_staged_file(
    path: str,
    status: str = "added",
    content: str = "",
    diff_text: str = "",
) -> StagedFile:
    return StagedFile(
        path=path,
        status=status,
        new_content=content.encode(),
        diff_text=diff_text,
        size_bytes=len(content),
    )


def _make_registry(response_content: str, *, fail: bool = False) -> ProviderRegistry:
    from tests.conftest import MockProvider

    provider = MockProvider(
        provider_name="mock_doc",
        response_content=response_content,
        should_fail=fail,
    )
    registry = ProviderRegistry()
    registry.register(provider)
    registry.set_primary(provider.name)
    return registry


# ---------------------------------------------------------------------------
# DocGenerator.analyze_post_commit
# ---------------------------------------------------------------------------


class TestPostCommitTrigger:
    @pytest.mark.asyncio
    async def test_new_project_trigger_when_no_readme(
        self, vcaias_repo: VcaiasRepo, tmp_git_repo: pygit2.Repository
    ) -> None:
        """When there is no README.md, a new project doc should be generated."""
        # The tmp_git_repo fixture creates a README.md — remove it for this test
        readme = Path(tmp_git_repo.workdir) / "README.md"
        if readme.exists():
            readme.unlink()

        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [_make_staged_file("main.py", content="def main(): pass\n")]
        result = await generator.analyze_post_commit(staged)

        assert result is not None
        assert result.trigger == DocTrigger.NEW_PROJECT
        assert result.has_content
        assert "My Project" in result.full_markdown

    @pytest.mark.asyncio
    async def test_new_feature_trigger_when_readme_exists_and_new_class(
        self, vcaias_repo: VcaiasRepo, tmp_git_repo: pygit2.Repository
    ) -> None:
        """When README exists but a new class is in the diff, trigger new_feature."""
        workdir = Path(tmp_git_repo.workdir)
        (workdir / "README.md").write_text("# Existing\n")

        registry = _make_registry(_FEATURE_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [
            _make_staged_file(
                "auth.py",
                status="added",
                content="class AuthManager:\n    pass\n",
                diff_text="\n+class AuthManager:\n+    pass\n",
            )
        ]
        result = await generator.analyze_post_commit(staged)

        assert result is not None
        assert result.trigger == DocTrigger.NEW_FEATURE

    @pytest.mark.asyncio
    async def test_no_trigger_when_readme_exists_and_only_modified_files(
        self, vcaias_repo: VcaiasRepo, tmp_git_repo: pygit2.Repository
    ) -> None:
        """When README exists and only files are modified (not added), return None."""
        workdir = Path(tmp_git_repo.workdir)
        (workdir / "README.md").write_text("# Existing\n")

        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [_make_staged_file("main.py", status="modified", content="x = 1\n")]
        result = await generator.analyze_post_commit(staged)

        assert result is None

    @pytest.mark.asyncio
    async def test_post_commit_suppressed_when_disabled(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        """auto_generate_on_commit=False means no doc is generated."""
        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config(auto_generate=False)
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [_make_staged_file("main.py")]
        result = await generator.analyze_post_commit(staged)

        assert result is None

    @pytest.mark.asyncio
    async def test_ai_failure_returns_none(self, vcaias_repo: VcaiasRepo) -> None:
        """If all AI providers fail, the result is None (graceful degradation)."""
        registry = _make_registry(_DOC_PAYLOAD, fail=True)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [_make_staged_file("main.py", content="def f(): pass\n")]
        result = await generator.analyze_post_commit(staged)

        assert result is None

    @pytest.mark.asyncio
    async def test_docs_disabled_returns_none(self, vcaias_repo: VcaiasRepo) -> None:
        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config(docs_enabled=False)
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [_make_staged_file("main.py")]
        result = await generator.analyze_post_commit(staged)

        assert result is None


# ---------------------------------------------------------------------------
# DocGenerator.generate_standalone
# ---------------------------------------------------------------------------


class TestStandaloneGeneration:
    @pytest.mark.asyncio
    async def test_generate_produces_readme_content(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        result = await generator.generate_standalone()

        assert result is not None
        assert result.trigger == DocTrigger.MANUAL_GENERATE
        assert result.target_path.name == "README.md"
        assert result.has_content
        assert result.ai_provider_used == "mock_doc"

    @pytest.mark.asyncio
    async def test_update_mode_sets_is_update_flag(
        self, vcaias_repo: VcaiasRepo, tmp_git_repo: pygit2.Repository
    ) -> None:
        workdir = Path(tmp_git_repo.workdir)
        readme = workdir / "README.md"
        readme.write_text("# Old Content\n")

        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        result = await generator.generate_standalone(update_only=True)

        assert result is not None
        assert result.trigger == DocTrigger.MANUAL_UPDATE
        assert result.is_update
        assert result.existing_content == "# Old Content\n"

    @pytest.mark.asyncio
    async def test_scope_sets_target_path(
        self, vcaias_repo: VcaiasRepo, tmp_git_repo: pygit2.Repository
    ) -> None:
        workdir = Path(tmp_git_repo.workdir)
        sub = workdir / "auth"
        sub.mkdir()

        registry = _make_registry(_DOC_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        result = await generator.generate_standalone(scope="auth")

        assert result is not None
        assert result.target_path == sub / "README.md"

    @pytest.mark.asyncio
    async def test_ai_unavailable_returns_none(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        config = _make_config(ai_enabled=False)
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=None)

        result = await generator.generate_standalone()

        assert result is None


# ---------------------------------------------------------------------------
# DocGenerationResult helpers
# ---------------------------------------------------------------------------


class TestDocGenerationResult:
    def test_full_markdown_from_content_field(self) -> None:
        from vcaias.core.doc_generator import DocGenerationResult

        result = DocGenerationResult(
            trigger=DocTrigger.MANUAL_GENERATE,
            title="Title",
            content="# Title\n\nBody.\n",
            sections=[],
            pending_questions=[],
            target_path=Path("README.md"),
        )
        assert result.full_markdown == "# Title\n\nBody.\n"

    def test_full_markdown_assembled_from_sections(self) -> None:
        from vcaias.core.doc_generator import DocGenerationResult, GeneratedSection

        result = DocGenerationResult(
            trigger=DocTrigger.MANUAL_GENERATE,
            title="My App",
            content="",
            sections=[
                GeneratedSection(heading="Overview", content="A tool."),
                GeneratedSection(heading="Usage", content="Run it."),
            ],
            pending_questions=[],
            target_path=Path("README.md"),
        )
        md = result.full_markdown
        assert "# My App" in md
        assert "## Overview" in md
        assert "## Usage" in md

    def test_has_content_false_when_empty(self) -> None:
        from vcaias.core.doc_generator import DocGenerationResult

        result = DocGenerationResult(
            trigger=DocTrigger.MANUAL_GENERATE,
            title="",
            content="",
            sections=[],
            pending_questions=[],
            target_path=Path("README.md"),
        )
        assert not result.has_content


# ---------------------------------------------------------------------------
# New-feature detection heuristics
# ---------------------------------------------------------------------------


class TestNewFeatureDetection:
    @pytest.mark.asyncio
    async def test_two_new_files_triggers_new_feature(
        self, vcaias_repo: VcaiasRepo, tmp_git_repo: pygit2.Repository
    ) -> None:
        workdir = Path(tmp_git_repo.workdir)
        (workdir / "README.md").write_text("# Existing\n")

        registry = _make_registry(_FEATURE_PAYLOAD)
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=registry)

        staged = [
            _make_staged_file("module_a.py", status="added", content="x = 1\n"),
            _make_staged_file("module_b.py", status="added", content="y = 2\n"),
        ]
        result = await generator.analyze_post_commit(staged)

        assert result is not None
        assert result.trigger == DocTrigger.NEW_FEATURE

    def test_has_new_feature_signal_class_in_diff(self, vcaias_repo: VcaiasRepo) -> None:
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=None)

        staged = [
            _make_staged_file(
                "auth.py",
                status="modified",
                diff_text="\n+class AuthService:\n+    pass\n",
            )
        ]
        assert generator._has_new_feature_signal(staged) is True

    def test_has_new_feature_signal_empty_list(self, vcaias_repo: VcaiasRepo) -> None:
        config = _make_config()
        generator = DocGenerator(repo=vcaias_repo, config=config, registry=None)

        assert generator._has_new_feature_signal([]) is False
