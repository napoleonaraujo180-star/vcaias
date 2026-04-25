"""Severity levels, threshold logic, and commit blocking rules."""

from __future__ import annotations

from vcaias.core.findings import AnalysisReport, Finding, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("core.severity")


def severity_from_string(value: str) -> Severity:
    """Convert a string threshold to a Severity enum."""
    mapping = {
        "critical": Severity.CRITICAL,
        "high": Severity.HIGH,
        "medium": Severity.MEDIUM,
        "low": Severity.LOW,
        "info": Severity.INFO,
    }
    return mapping.get(value.lower(), Severity.MEDIUM)


class BlockDecision:
    """Encapsulates the decision about whether a commit should be blocked."""

    def __init__(
        self,
        blocked: bool,
        reason: str,
        blocking_findings: list[Finding],
        warning_findings: list[Finding],
    ) -> None:
        self.blocked = blocked
        self.reason = reason
        self.blocking_findings = blocking_findings
        self.warning_findings = warning_findings


def evaluate_blocking(
    report: AnalysisReport,
    severity_threshold: str = "medium",
    max_high_before_block: int = 3,
    block_on_critical_security: bool = True,
) -> BlockDecision:
    """Evaluate whether findings should block a commit.

    Rules:
    1. CRITICAL findings always block.
    2. If security blocking is enabled, CRITICAL security findings block.
    3. If HIGH findings exceed max_high_before_block, block.
    4. Everything at or above threshold is a warning.
    """
    threshold = severity_from_string(severity_threshold)

    blocking: list[Finding] = []
    warnings: list[Finding] = []

    for finding in report.findings:
        if finding.severity == Severity.CRITICAL:
            blocking.append(finding)
        elif finding.severity == Severity.HIGH:
            warnings.append(finding)
        elif finding.severity >= threshold:
            warnings.append(finding)

    # Check HIGH findings count
    high_findings = [f for f in warnings if f.severity == Severity.HIGH]
    if len(high_findings) > max_high_before_block:
        blocking.extend(high_findings)
        warnings = [f for f in warnings if f.severity != Severity.HIGH]

    if blocking:
        reason = f"{len(blocking)} blocking finding(s) detected"
        if any(f.severity == Severity.CRITICAL for f in blocking):
            reason = f"{len(blocking)} critical/blocking finding(s) detected"
        return BlockDecision(
            blocked=True,
            reason=reason,
            blocking_findings=blocking,
            warning_findings=warnings,
        )

    return BlockDecision(
        blocked=False,
        reason="",
        blocking_findings=[],
        warning_findings=warnings,
    )
