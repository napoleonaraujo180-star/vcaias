"""Analysis orchestrator: coordinates parallel static + AI analysis.

The orchestrator receives enriched file diffs, runs static analysis and
AI analysis concurrently, merges the results, applies confidence scoring,
deduplicates findings, and returns an AnalysisReport.
"""

from __future__ import annotations

import asyncio
import time

from vcaias.ai.confidence import apply_confidence_scores
from vcaias.ai.prompt_builder import build_pre_commit_prompt
from vcaias.ai.registry import ProviderRegistry
from vcaias.ai.response_parser import parse_findings_response
from vcaias.cache.analysis_cache import AnalysisCache
from vcaias.core.diff_analyzer import (
    DiffAnalyzer,
    EnrichedFileDiff,
    deduplicate_findings,
)
from vcaias.core.findings import AnalysisReport, Finding
from vcaias.utils.logging import get_logger

logger = get_logger("core.analysis")

DEFAULT_AI_TIMEOUT = 8.0  # seconds


class AnalysisOrchestrator:
    """Coordinates parallel static and AI analysis across staged files.

    Pipeline:
    1. For each file, check cache.
    2. Uncached files: run static analysis (tree-sitter heuristics) and
       AI analysis (LLM) in parallel.
    3. Apply confidence scoring (with corroboration bonus from static).
    4. Deduplicate findings.
    5. Store fresh results in cache.
    """

    def __init__(
        self,
        registry: ProviderRegistry | None,
        diff_analyzer: DiffAnalyzer | None = None,
        cache: AnalysisCache | None = None,
        ai_timeout: float = DEFAULT_AI_TIMEOUT,
        config_dict: dict | None = None,
    ) -> None:
        self._registry = registry
        self._analyzer = diff_analyzer or DiffAnalyzer()
        self._cache = cache
        self._ai_timeout = ai_timeout
        self._config_dict = config_dict or {}

    async def analyze(
        self,
        enriched_files: list[EnrichedFileDiff],
        *,
        project_rules: str = "",
    ) -> AnalysisReport:
        """Run full analysis pipeline on the enriched files."""
        start = time.perf_counter()

        all_findings: list[Finding] = []
        provider_used: str | None = None
        files_needing_ai: list[EnrichedFileDiff] = []

        # Step 1: Check cache for each file
        for enriched in enriched_files:
            cached = self._check_cache(enriched)
            if cached is not None:
                logger.debug("Cache hit for %s (%d findings)", enriched.path, len(cached))
                all_findings.extend(cached)
            else:
                files_needing_ai.append(enriched)

        # Step 2: Run static analysis on uncached files
        static_findings_by_file: dict[str, list[Finding]] = {}
        for enriched in files_needing_ai:
            static_findings_by_file[enriched.path] = self._run_static_analysis(enriched)

        # Step 3: Run AI analysis on uncached files (parallel, with timeout)
        ai_findings_by_file: dict[str, list[Finding]] = {}
        if files_needing_ai and self._registry:
            ai_findings_by_file, provider_used = await self._run_ai_analysis(
                files_needing_ai, project_rules=project_rules
            )

        # Step 4: Merge per-file and apply confidence scoring
        for enriched in files_needing_ai:
            static = static_findings_by_file.get(enriched.path, [])
            ai = ai_findings_by_file.get(enriched.path, [])

            # Apply confidence scoring to AI findings (with corroboration from static)
            scored_ai = apply_confidence_scores(ai, static_findings=static)

            combined = scored_ai + static
            all_findings.extend(combined)

            # Cache the fresh results
            self._store_cache(enriched, combined)

        # Step 5: Global deduplication
        deduplicated = deduplicate_findings(all_findings)

        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "Analysis complete: %d files, %d findings (%d after dedup), %.0fms",
            len(enriched_files),
            len(all_findings),
            len(deduplicated),
            elapsed_ms,
        )

        return AnalysisReport(
            findings=deduplicated,
            files_analyzed=len(enriched_files),
            analysis_time_ms=elapsed_ms,
            ai_provider_used=provider_used,
        )

    def _check_cache(self, enriched: EnrichedFileDiff) -> list[Finding] | None:
        if self._cache is None or not self._cache.enabled:
            return None
        if enriched.staged_file.new_content is None:
            return None
        return self._cache.get(
            enriched.path,
            enriched.staged_file.new_content,
            self._config_dict,
        )

    def _store_cache(self, enriched: EnrichedFileDiff, findings: list[Finding]) -> None:
        if self._cache is None or not self._cache.enabled:
            return
        if enriched.staged_file.new_content is None:
            return
        self._cache.put(
            enriched.path,
            enriched.staged_file.new_content,
            self._config_dict,
            findings,
        )

    def _run_static_analysis(self, enriched: EnrichedFileDiff) -> list[Finding]:
        """Run static security checks: Bandit (Python), Semgrep (all), custom rules."""
        from pathlib import Path

        from vcaias.analysis.bandit_runner import run_bandit
        from vcaias.analysis.rules_engine import RulesEngine, rules_from_config
        from vcaias.analysis.semgrep_runner import run_semgrep

        file_path = enriched.path
        content: bytes | None = enriched.staged_file.new_content
        findings: list[Finding] = []

        # Bandit: Python only
        if Path(file_path).suffix.lower() == ".py":
            findings.extend(run_bandit(file_path, content))

        # Semgrep: all file types
        findings.extend(run_semgrep(file_path, content))

        # Custom regex rules from config
        custom_rules = self._config_dict.get("security", {}).get("custom_rules", [])
        if custom_rules:
            engine = RulesEngine(rules_from_config(custom_rules))
            text = ""
            if content is not None:
                try:
                    text = content.decode("utf-8", errors="replace")
                except Exception:
                    pass
            if text:
                findings.extend(engine.scan(file_path, text))

        return findings

    async def _run_ai_analysis(
        self,
        enriched_files: list[EnrichedFileDiff],
        *,
        project_rules: str,
    ) -> tuple[dict[str, list[Finding]], str | None]:
        """Run AI analysis on a batch of files. Returns per-file findings + provider used."""
        if not self._registry:
            return {}, None

        file_contexts = [e.to_file_context() for e in enriched_files]
        messages = build_pre_commit_prompt(file_contexts, project_rules=project_rules)

        try:
            response = await asyncio.wait_for(
                self._registry.complete_with_fallback(
                    messages,
                    response_format="json",
                    max_tokens=4096,
                ),
                timeout=self._ai_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("AI analysis timed out after %.1fs", self._ai_timeout)
            return {}, None

        if response is None:
            logger.warning("AI providers unavailable, proceeding with static analysis only")
            return {}, None

        findings = parse_findings_response(response)

        # Group findings by file_path
        by_file: dict[str, list[Finding]] = {}
        for f in findings:
            by_file.setdefault(f.file_path, []).append(f)

        return by_file, response.provider
