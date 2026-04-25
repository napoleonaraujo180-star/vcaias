"""Composite security scanner — orchestrates all security subsystems.

Subsystems (in order of execution):
  1. Bandit      — Python-specific static analysis
  2. Semgrep     — OWASP + secrets rules (multi-language)
  3. Custom rules — regex patterns from .vcaias.yml
  4. CVE checker — OSV.dev queries for known vulnerabilities
  5. License     — dependency license compliance
  6. AI augment  — LLM reviews static findings for false positives + fix suggestions

All subsystems are opt-in via SecurityConfig.  The scanner returns a single
SecurityScanResult that the CLI and pre-commit pipeline both consume.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path

from vcaias.analysis.bandit_runner import run_bandit
from vcaias.analysis.cve_checker import scan_project_manifests
from vcaias.analysis.license_checker import check_licenses
from vcaias.analysis.rules_engine import RulesEngine, rules_from_config
from vcaias.analysis.semgrep_runner import run_semgrep
from vcaias.core.diff_analyzer import deduplicate_findings
from vcaias.core.findings import AnalysisReport, Finding, FindingCategory
from vcaias.utils.logging import get_logger

logger = get_logger("core.security_scanner")


@dataclass
class SecurityScanResult:
    report: AnalysisReport
    ai_provider_used: str | None = None
    scan_time_ms: float = 0.0
    files_scanned: int = 0
    cve_findings: list[Finding] = field(default_factory=list)
    license_findings: list[Finding] = field(default_factory=list)


class SecurityScanner:
    """Orchestrates all security scanning subsystems.

    Parameters
    ----------
    config:
        The ``SecurityConfig`` section of the resolved VcaiasConfig.
    registry:
        An optional ProviderRegistry for AI augmentation.
    project_dir:
        Root directory of the project (for CVE/license manifest discovery).
    ai_timeout:
        Seconds to wait for AI analysis before falling back to static-only.
    """

    def __init__(
        self,
        config,  # SecurityConfig — avoid circular import by using duck typing
        registry=None,  # ProviderRegistry | None
        project_dir: Path | None = None,
        ai_timeout: float = 8.0,
    ) -> None:
        self._config = config
        self._registry = registry
        self._project_dir = project_dir or Path.cwd()
        self._ai_timeout = ai_timeout
        self._rules_engine = RulesEngine(rules_from_config(config.custom_rules))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def scan_files(
        self,
        files: list[tuple[str, bytes | None]],
    ) -> SecurityScanResult:
        """Scan a list of (path, content) pairs.

        *content* may be ``None`` when the file exists on disk and should be
        read from there.  Staged files pass their in-memory bytes here.
        """
        start = time.perf_counter()
        all_findings: list[Finding] = []

        # 1–3: static per-file analysis (sync, but fast)
        for file_path, content in files:
            all_findings.extend(self._scan_one_file(file_path, content))

        # 4: CVE check (async, network)
        cve_findings: list[Finding] = []
        if self._config.cve_check:
            try:
                cve_findings = await asyncio.wait_for(
                    scan_project_manifests(self._project_dir),
                    timeout=self._ai_timeout,
                )
                all_findings.extend(cve_findings)
            except asyncio.TimeoutError:
                logger.warning("CVE check timed out")

        # 5: License check (sync, local)
        license_findings: list[Finding] = []
        if self._config.license_check:
            license_findings = check_licenses(
                self._project_dir,
                self._config.allowed_licenses,
            )
            all_findings.extend(license_findings)

        # 6: AI augmentation (async)
        ai_provider: str | None = None
        security_findings = [f for f in all_findings if f.category == FindingCategory.SECURITY]
        if self._config.ai_augmentation and self._registry and security_findings:
            ai_provider = await self._ai_augment(security_findings, all_findings)

        deduplicated = deduplicate_findings(all_findings)
        elapsed_ms = (time.perf_counter() - start) * 1000

        report = AnalysisReport(
            findings=deduplicated,
            files_analyzed=len(files),
            analysis_time_ms=elapsed_ms,
            ai_provider_used=ai_provider,
        )

        return SecurityScanResult(
            report=report,
            ai_provider_used=ai_provider,
            scan_time_ms=elapsed_ms,
            files_scanned=len(files),
            cve_findings=cve_findings,
            license_findings=license_findings,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _scan_one_file(self, file_path: str, content: bytes | None) -> list[Finding]:
        findings: list[Finding] = []
        extension = Path(file_path).suffix.lower()

        # Bandit: Python only
        if extension == ".py":
            findings.extend(run_bandit(file_path, content))

        # Semgrep: all files
        findings.extend(run_semgrep(file_path, content))

        # Custom rules (regex, works on text)
        if content is not None:
            try:
                text = content.decode("utf-8", errors="replace")
            except Exception:
                text = ""
        else:
            try:
                text = Path(file_path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""

        if text:
            findings.extend(self._rules_engine.scan(file_path, text))

        return findings

    async def _ai_augment(
        self,
        security_findings: list[Finding],
        all_findings: list[Finding],
    ) -> str | None:
        """Send existing security findings to the LLM for FP review and better suggestions."""
        if not self._registry:
            return None

        from vcaias.ai.base import AIMessage

        findings_summary = "\n".join(
            f"- [{f.severity.value}] {f.file_path}:{f.line_start} — {f.title}: {f.description}"
            for f in security_findings[:20]  # cap to avoid token overrun
        )

        messages = [
            AIMessage.system(
                "You are a security expert reviewing static-analysis findings. "
                "For each finding, decide if it is a false positive (FP) or genuine. "
                "For genuine findings, suggest a concrete fix if not already suggested. "
                "Respond with JSON: {\"reviews\": [{\"title\": \"...\", \"is_fp\": bool, "
                "\"suggestion\": \"...\"}]}"
            ),
            AIMessage.user(
                f"Review these static analysis security findings:\n{findings_summary}"
            ),
        ]

        try:
            response = await asyncio.wait_for(
                self._registry.complete_with_fallback(
                    messages, response_format="json", max_tokens=2048
                ),
                timeout=self._ai_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("AI security augmentation timed out")
            return None

        if response is None:
            return None

        # Apply AI suggestions back to existing findings in-place
        try:
            import json
            data = json.loads(response.content)
            for review in data.get("reviews", []):
                title = review.get("title", "")
                suggestion = review.get("suggestion", "")
                for f in all_findings:
                    if f.title == title and suggestion and not f.suggestion:
                        # Pydantic models are normally immutable; use model_copy
                        idx = all_findings.index(f)
                        all_findings[idx] = f.model_copy(update={"suggestion": suggestion})
        except Exception as exc:
            logger.debug("AI augmentation parse error: %s", exc)

        return response.provider
