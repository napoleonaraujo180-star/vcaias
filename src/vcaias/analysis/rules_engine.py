"""Custom YAML-defined pattern rules engine.

Users define regex-based rules in .vcaias.yml under ``security.custom_rules``.
Each rule is applied to matching file content; findings are returned as
standard Finding objects so they flow through the same display/blocking pipeline.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("analysis.rules_engine")


@dataclass(frozen=True)
class CustomRule:
    id: str
    name: str
    pattern: str
    severity: str = "MEDIUM"
    description: str = ""
    suggestion: str = ""
    file_glob: str = "*"
    category: str = "SECURITY"
    enabled: bool = True


def rules_from_config(raw_rules: list[dict]) -> list[CustomRule]:
    """Build CustomRule objects from the raw list loaded from .vcaias.yml."""
    result: list[CustomRule] = []
    for raw in raw_rules:
        if not raw.get("id") or not raw.get("pattern"):
            logger.debug("Skipping invalid custom rule: %s", raw)
            continue
        result.append(
            CustomRule(
                id=raw["id"],
                name=raw.get("name", raw["id"]),
                pattern=raw["pattern"],
                severity=raw.get("severity", "MEDIUM"),
                description=raw.get("description", ""),
                suggestion=raw.get("suggestion", ""),
                file_glob=raw.get("file_glob", "*"),
                category=raw.get("category", "SECURITY"),
                enabled=raw.get("enabled", True),
            )
        )
    return result


class RulesEngine:
    """Applies custom regex rules against file content."""

    def __init__(self, rules: list[CustomRule]) -> None:
        self._rules = [r for r in rules if r.enabled]
        self._compiled: dict[str, re.Pattern[str]] = {}
        for rule in self._rules:
            try:
                self._compiled[rule.id] = re.compile(rule.pattern, re.MULTILINE)
            except re.error as exc:
                logger.warning("Invalid regex in custom rule '%s': %s", rule.id, exc)

    def scan(self, file_path: str, content: str) -> list[Finding]:
        """Apply all enabled rules to *content* and return findings."""
        findings: list[Finding] = []
        for rule in self._rules:
            if rule.id not in self._compiled:
                continue
            if rule.file_glob != "*" and not fnmatch.fnmatch(file_path, rule.file_glob):
                continue

            for match in self._compiled[rule.id].finditer(content):
                line_start = content[: match.start()].count("\n") + 1
                try:
                    category = FindingCategory(rule.category)
                except ValueError:
                    category = FindingCategory.SECURITY
                try:
                    severity = Severity(rule.severity.upper())
                except ValueError:
                    severity = Severity.MEDIUM

                findings.append(
                    Finding(
                        category=category,
                        severity=severity,
                        title=rule.name,
                        description=rule.description or f"Pattern matched: {rule.pattern}",
                        file_path=file_path,
                        line_start=line_start,
                        suggestion=rule.suggestion or None,
                        confidence=0.75,
                        source=f"static:rules:{rule.id}",
                    )
                )

        logger.debug("RulesEngine: %d finding(s) in %s", len(findings), file_path)
        return findings
