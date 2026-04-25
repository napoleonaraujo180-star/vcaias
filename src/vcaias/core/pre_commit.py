"""Pre-commit pipeline coordinator.

This module orchestrates the complete pre-commit analysis flow:
    staged-file extraction  ->  diff analysis  ->  parallel static + AI
    analysis  ->  severity evaluation  ->  block / warn decision.

The CLI layer owns interactive prompts and the final passthrough to
``git commit``; this module returns a :class:`PreCommitResult` that fully
describes what happened so that the CLI can present it to the user.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from vcaias.ai.registry import ProviderRegistry, create_registry_from_config
from vcaias.cache.analysis_cache import AnalysisCache
from vcaias.config.schema import VcaiasConfig
from vcaias.core.analysis import AnalysisOrchestrator
from vcaias.core.diff_analyzer import DiffAnalyzer, EnrichedFileDiff
from vcaias.core.findings import AnalysisReport
from vcaias.core.severity import BlockDecision, evaluate_blocking
from vcaias.git.repository import VcaiasRepo
from vcaias.git.staging import StagedFile, get_staged_files
from vcaias.utils.logging import get_logger

logger = get_logger("core.pre_commit")

# Skip files larger than this (in bytes). Huge files often aren't source code
# and would blow our token budget anyway.
MAX_FILE_SIZE_BYTES = 512 * 1024  # 512 KB


@dataclass
class PreCommitResult:
    """Outcome of running the pre-commit pipeline."""

    staged_files: list[StagedFile]
    enriched_files: list[EnrichedFileDiff]
    report: AnalysisReport
    decision: BlockDecision
    skipped_files: list[str]
    ai_enabled: bool

    @property
    def has_staged_changes(self) -> bool:
        return len(self.staged_files) > 0

    @property
    def should_block(self) -> bool:
        return self.decision.blocked

    @property
    def has_warnings(self) -> bool:
        return len(self.decision.warning_findings) > 0


class PreCommitPipeline:
    """High-level coordinator for the pre-commit analysis pipeline.

    The pipeline is async because the AI layer is async. Callers can run
    it with ``asyncio.run(pipeline.run())`` from the CLI entry point.
    """

    def __init__(
        self,
        repo: VcaiasRepo,
        config: VcaiasConfig,
        registry: ProviderRegistry | None = None,
        diff_analyzer: DiffAnalyzer | None = None,
        cache: AnalysisCache | None = None,
        skip_ai: bool = False,
    ) -> None:
        self._repo = repo
        self._config = config
        self._skip_ai = skip_ai
        self._diff_analyzer = diff_analyzer or DiffAnalyzer()

        # Wire up AI registry (may be None if AI disabled or skipped)
        if skip_ai or not config.ai.enabled:
            self._registry: ProviderRegistry | None = None
        else:
            self._registry = registry or create_registry_from_config(config.ai)

        # Wire up cache
        if cache is not None:
            self._cache: AnalysisCache | None = cache
        elif config.analysis.cache.enabled:
            self._cache = AnalysisCache(
                repo_workdir=repo.workdir,
                ttl_hours=config.analysis.cache.ttl_hours,
                enabled=True,
            )
        else:
            self._cache = None

        self._orchestrator = AnalysisOrchestrator(
            registry=self._registry,
            diff_analyzer=self._diff_analyzer,
            cache=self._cache,
            ai_timeout=float(config.ai.timeout_seconds),
            config_dict=config.model_dump(),
        )

    async def run(self) -> PreCommitResult:
        """Run the full pre-commit pipeline and return the outcome."""
        staged = get_staged_files(self._repo, context_lines=self._config.analysis.pre_commit.context_lines)

        if not staged:
            return PreCommitResult(
                staged_files=[],
                enriched_files=[],
                report=AnalysisReport(),
                decision=BlockDecision(
                    blocked=False,
                    reason="",
                    blocking_findings=[],
                    warning_findings=[],
                ),
                skipped_files=[],
                ai_enabled=self._registry is not None,
            )

        # Filter out files we don't want to analyze (too big, binary, deleted, etc.)
        analyzable, skipped = self._partition_files(staged)

        # Enrich each staged file with tree-sitter semantic info.
        enriched: list[EnrichedFileDiff] = [
            self._diff_analyzer.analyze(sf) for sf in analyzable
        ]

        # Load project-specific rules for prompt context (optional file).
        project_rules = self._load_project_rules()

        # Run the orchestrator
        report = await self._orchestrator.analyze(
            enriched,
            project_rules=project_rules,
        )

        # Evaluate block decision based on config thresholds
        decision = evaluate_blocking(
            report,
            severity_threshold=self._config.analysis.pre_commit.severity_threshold,
            max_high_before_block=self._config.analysis.pre_commit.max_findings_before_block,
            block_on_critical_security=self._config.security.block_on_critical,
        )

        return PreCommitResult(
            staged_files=staged,
            enriched_files=enriched,
            report=report,
            decision=decision,
            skipped_files=skipped,
            ai_enabled=self._registry is not None,
        )

    def _partition_files(
        self, staged: list[StagedFile]
    ) -> tuple[list[StagedFile], list[str]]:
        """Split staged files into (analyzable, skipped-paths)."""
        analyzable: list[StagedFile] = []
        skipped: list[str] = []

        allowed_languages = set(self._config.analysis.pre_commit.languages)

        for sf in staged:
            # Deleted files: nothing to analyze in the new tree
            if sf.is_deleted:
                skipped.append(f"{sf.path} (deleted)")
                continue

            # No content read (e.g., submodule pointer)
            if sf.new_content is None:
                skipped.append(f"{sf.path} (no content)")
                continue

            # Size cap
            if sf.size_bytes > MAX_FILE_SIZE_BYTES:
                skipped.append(f"{sf.path} (> {MAX_FILE_SIZE_BYTES // 1024}KB)")
                logger.debug("Skipping large file: %s (%d bytes)", sf.path, sf.size_bytes)
                continue

            # Binary content sniff (if any NUL byte in first 8 KB)
            if self._looks_binary(sf.new_content):
                skipped.append(f"{sf.path} (binary)")
                continue

            # Language gate: if language isn't in allow list, still analyze
            # (the orchestrator will gracefully handle unknown languages)
            lang = self._diff_analyzer.language_registry.detect_language(sf.path)
            if lang is not None and allowed_languages and lang.name not in allowed_languages:
                skipped.append(f"{sf.path} (language '{lang.name}' not enabled)")
                continue

            analyzable.append(sf)

        return analyzable, skipped

    @staticmethod
    def _looks_binary(content: bytes) -> bool:
        """Rough heuristic: if the first 8 KB contains a NUL byte, it's binary."""
        return b"\x00" in content[:8192]

    def _load_project_rules(self) -> str:
        """Load project-specific rules from .vcaias/rules.md if present."""
        try:
            rules_path = self._repo.workdir / ".vcaias" / "rules.md"
            if rules_path.is_file():
                return rules_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.debug("Could not load project rules: %s", e)
        return ""
