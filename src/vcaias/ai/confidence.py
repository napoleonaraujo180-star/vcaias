"""Confidence scoring for AI-generated findings.

Assigns a confidence score (0.0-1.0) to each AI finding based on heuristics.
This module is designed to be replaced with a learned model later.
"""

from __future__ import annotations

from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("ai.confidence")

# Base confidence by category -- some categories are inherently more reliable
_CATEGORY_BASE: dict[FindingCategory, float] = {
    FindingCategory.SECURITY: 0.80,
    FindingCategory.BUG: 0.70,
    FindingCategory.DEPENDENCY: 0.75,
    FindingCategory.COMPLEXITY: 0.65,
    FindingCategory.STYLE: 0.60,
}

# Bonus for findings corroborated by static analysis
STATIC_CORROBORATION_BONUS = 0.15

# Penalty for findings with vague descriptions
VAGUE_DESCRIPTION_PENALTY = 0.20

# Minimum description length to be considered specific
MIN_SPECIFIC_DESCRIPTION_LENGTH = 50


def score_finding(
    finding: Finding,
    corroborated_by_static: bool = False,
) -> float:
    """Compute a confidence score for a single AI finding.

    Factors:
    1. Base confidence by finding category.
    2. Bonus if static analysis corroborates the finding.
    3. Penalty if the description is too vague/short.
    4. Higher confidence for findings with specific line numbers.
    5. Higher confidence for findings with concrete suggestions.

    Returns:
        A confidence score between 0.0 and 1.0.
    """
    score = _CATEGORY_BASE.get(finding.category, 0.65)

    # Corroboration bonus
    if corroborated_by_static:
        score += STATIC_CORROBORATION_BONUS

    # Specificity checks
    if len(finding.description) < MIN_SPECIFIC_DESCRIPTION_LENGTH:
        score -= VAGUE_DESCRIPTION_PENALTY

    if finding.line_start > 0:
        score += 0.05

    if finding.line_end is not None and finding.line_end > finding.line_start:
        score += 0.03

    if finding.suggestion:
        score += 0.05

    # Clamp to [0.1, 1.0]
    return max(0.1, min(1.0, round(score, 2)))


def apply_confidence_scores(
    findings: list[Finding],
    static_findings: list[Finding] | None = None,
) -> list[Finding]:
    """Apply confidence scores to a list of AI findings.

    If static_findings are provided, checks for corroboration (same file +
    overlapping line range + same category).
    """
    static = static_findings or []

    scored = []
    for finding in findings:
        corroborated = _is_corroborated(finding, static)
        confidence = score_finding(finding, corroborated_by_static=corroborated)
        scored.append(finding.model_copy(update={"confidence": confidence}))

    return scored


def _is_corroborated(finding: Finding, static_findings: list[Finding]) -> bool:
    """Check if an AI finding is corroborated by any static analysis finding."""
    for sf in static_findings:
        if sf.file_path != finding.file_path:
            continue
        if sf.category != finding.category:
            continue
        # Check for overlapping line ranges
        f_start = finding.line_start
        f_end = finding.line_end or finding.line_start
        s_start = sf.line_start
        s_end = sf.line_end or sf.line_start
        if f_start <= s_end and s_start <= f_end:
            return True
    return False
