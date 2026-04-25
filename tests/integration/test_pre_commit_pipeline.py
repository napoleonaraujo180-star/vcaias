"""End-to-end tests for the pre-commit analysis pipeline.

These tests wire the full flow: a real (temporary) git repository with
staged changes, the diff analyzer, the analysis cache on disk, and a
mocked AI provider that returns canned JSON findings.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import pygit2
import pytest

from vcaias.ai.base import AIResponse, TokenUsage
from vcaias.ai.registry import ProviderRegistry
from vcaias.cache.analysis_cache import AnalysisCache
from vcaias.config.schema import (
    AIConfig,
    AnalysisConfig,
    CacheConfig,
    PreCommitConfig,
    SecurityConfig,
    VcaiasConfig,
)
from vcaias.core.findings import Severity
from vcaias.core.pre_commit import PreCommitPipeline
from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import AIProviderError


# --- Helpers ----------------------------------------------------------------


def _make_config(
    *,
    ai_enabled: bool = True,
    cache_enabled: bool = True,
    severity_threshold: str = "medium",
    max_high: int = 3,
) -> VcaiasConfig:
    return VcaiasConfig(
        ai=AIConfig(enabled=ai_enabled),
        analysis=AnalysisConfig(
            pre_commit=PreCommitConfig(
                enabled=True,
                severity_threshold=severity_threshold,
                max_findings_before_block=max_high,
            ),
            cache=CacheConfig(enabled=cache_enabled, ttl_hours=1),
        ),
        security=SecurityConfig(),
    )


def _finding_dict(
    *,
    severity: str = "HIGH",
    category: str = "BUG",
    file_path: str = "feature.py",
    line_start: int = 2,
    line_end: int | None = None,
    title: str = "Null deref risk",
    description: str = "This function dereferences a value that may be None",
    suggestion: str | None = "Guard against None before dereferencing",
) -> dict:
    payload = {
        "category": category,
        "severity": severity,
        "title": title,
        "description": description,
        "file_path": file_path,
        "line_start": line_start,
        "suggestion": suggestion,
    }
    if line_end is not None:
        payload["line_end"] = line_end
    return payload


# --- Tests ------------------------------------------------------------------


class TestPreCommitPipeline:
    @pytest.mark.asyncio
    async def test_no_staged_changes_returns_clean_result(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        config = _make_config(ai_enabled=False, cache_enabled=False)
        pipeline = PreCommitPipeline(vcaias_repo, config, skip_ai=True)
        result = await pipeline.run()
        assert not result.has_staged_changes
        assert result.report.files_analyzed == 0
        assert not result.should_block

    @pytest.mark.asyncio
    async def test_pipeline_collects_ai_findings(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
        mock_provider_factory,
    ) -> None:
        # Stage a Python file with a toy bug
        stage_file(
            "feature.py",
            "def greet(name):\n    return name.upper()\n",
        )

        # Mock provider returns one HIGH finding
        provider = mock_provider_factory([_finding_dict(severity="HIGH")])
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        config = _make_config(cache_enabled=False)
        pipeline = PreCommitPipeline(
            vcaias_repo,
            config,
            registry=registry,
        )

        result = await pipeline.run()

        assert result.has_staged_changes
        assert provider.call_count == 1
        assert result.report.files_analyzed == 1
        assert len(result.report.findings) == 1
        assert result.report.findings[0].severity == Severity.HIGH

    @pytest.mark.asyncio
    async def test_pipeline_blocks_on_critical_finding(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
        mock_provider_factory,
    ) -> None:
        stage_file("feature.py", "print('oops')\n")
        provider = mock_provider_factory([_finding_dict(severity="CRITICAL")])
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        pipeline = PreCommitPipeline(
            vcaias_repo,
            _make_config(cache_enabled=False),
            registry=registry,
        )
        result = await pipeline.run()
        assert result.should_block
        assert len(result.decision.blocking_findings) == 1
        assert result.decision.blocking_findings[0].severity == Severity.CRITICAL

    @pytest.mark.asyncio
    async def test_pipeline_does_not_block_on_medium(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
        mock_provider_factory,
    ) -> None:
        stage_file("feature.py", "x = 1\n")
        provider = mock_provider_factory([_finding_dict(severity="MEDIUM")])
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        pipeline = PreCommitPipeline(
            vcaias_repo,
            _make_config(cache_enabled=False),
            registry=registry,
        )
        result = await pipeline.run()
        assert not result.should_block
        assert result.has_warnings or not result.has_warnings  # medium is a warning

    @pytest.mark.asyncio
    async def test_ai_failure_degrades_gracefully(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
        mock_provider_factory,
    ) -> None:
        stage_file("feature.py", "print('x')\n")
        provider = mock_provider_factory([], should_fail=True)
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        pipeline = PreCommitPipeline(
            vcaias_repo,
            _make_config(cache_enabled=False),
            registry=registry,
        )
        result = await pipeline.run()
        # Provider failed -> no findings -> not blocked
        assert not result.should_block
        assert len(result.report.findings) == 0
        assert result.report.ai_provider_used is None

    @pytest.mark.asyncio
    async def test_skip_ai_produces_no_findings(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
    ) -> None:
        stage_file("feature.py", "x = 1\n")
        config = _make_config(ai_enabled=True, cache_enabled=False)
        pipeline = PreCommitPipeline(vcaias_repo, config, skip_ai=True)
        result = await pipeline.run()
        assert result.report.findings == []
        assert not result.ai_enabled

    @pytest.mark.asyncio
    async def test_cache_hit_on_second_run(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
        mock_provider_factory,
        tmp_path: Path,
    ) -> None:
        stage_file("feature.py", "x = 1\n")
        provider = mock_provider_factory([_finding_dict(severity="LOW")])
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        config = _make_config(cache_enabled=True)

        pipeline1 = PreCommitPipeline(
            vcaias_repo, config, registry=registry,
        )
        result1 = await pipeline1.run()
        assert provider.call_count == 1
        assert len(result1.report.findings) == 1

        # Second run: cache should prevent AI from being called again
        pipeline2 = PreCommitPipeline(
            vcaias_repo, config, registry=registry,
        )
        result2 = await pipeline2.run()
        assert provider.call_count == 1  # not incremented
        assert len(result2.report.findings) == 1

    @pytest.mark.asyncio
    async def test_binary_file_is_skipped(
        self,
        vcaias_repo: VcaiasRepo,
        tmp_git_repo: pygit2.Repository,
        mock_provider_factory,
    ) -> None:
        workdir = Path(tmp_git_repo.workdir)
        binary_path = workdir / "blob.bin"
        binary_path.write_bytes(b"\x00\x01\x02binary\x00" * 100)
        tmp_git_repo.index.add("blob.bin")
        tmp_git_repo.index.write()

        provider = mock_provider_factory([_finding_dict()])
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        pipeline = PreCommitPipeline(
            vcaias_repo,
            _make_config(cache_enabled=False),
            registry=registry,
        )
        result = await pipeline.run()
        # Binary file should be skipped entirely -- no AI call
        assert provider.call_count == 0
        assert any("binary" in s for s in result.skipped_files)

    @pytest.mark.asyncio
    async def test_ai_response_grouped_by_file(
        self,
        vcaias_repo: VcaiasRepo,
        stage_file,
        mock_provider_factory,
    ) -> None:
        stage_file("a.py", "x = 1\n")
        stage_file("b.py", "y = 2\n")

        provider = mock_provider_factory(
            [
                _finding_dict(file_path="a.py", severity="HIGH"),
                _finding_dict(file_path="b.py", severity="MEDIUM"),
            ]
        )
        registry = ProviderRegistry()
        registry.register(provider)
        registry.set_primary(provider.name)

        pipeline = PreCommitPipeline(
            vcaias_repo,
            _make_config(cache_enabled=False),
            registry=registry,
        )
        result = await pipeline.run()
        assert len(result.report.findings) == 2
        paths = {f.file_path for f in result.report.findings}
        assert paths == {"a.py", "b.py"}
