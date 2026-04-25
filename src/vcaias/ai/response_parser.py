"""Parse structured JSON responses from LLMs into Finding models."""

from __future__ import annotations

import json
import re

from vcaias.ai.base import AIResponse
from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("ai.response_parser")


def _extract_json(text: str) -> str:
    """Extract JSON from a response that may contain markdown fences or extra text."""
    # Try to find JSON in code blocks first
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if match:
        return match.group(1).strip()

    # Try to find a JSON object directly
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return match.group(0)

    return text.strip()


def _normalize_category(value: str) -> FindingCategory:
    """Normalize a category string from LLM output to FindingCategory."""
    mapping = {
        "bug": FindingCategory.BUG,
        "style": FindingCategory.STYLE,
        "security": FindingCategory.SECURITY,
        "dependency": FindingCategory.DEPENDENCY,
        "complexity": FindingCategory.COMPLEXITY,
    }
    return mapping.get(value.lower(), FindingCategory.BUG)


def _normalize_severity(value: str) -> Severity:
    """Normalize a severity string from LLM output to Severity."""
    mapping = {
        "critical": Severity.CRITICAL,
        "high": Severity.HIGH,
        "medium": Severity.MEDIUM,
        "low": Severity.LOW,
        "info": Severity.INFO,
    }
    return mapping.get(value.lower(), Severity.MEDIUM)


def parse_findings_response(
    response: AIResponse,
    default_source: str | None = None,
) -> list[Finding]:
    """Parse an LLM response into a list of Finding objects.

    Expects the response to contain JSON with a "findings" array.
    Falls back to regex-based extraction on malformed JSON.
    """
    source = default_source or f"ai:{response.provider}"
    raw = _extract_json(response.content)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Failed to parse JSON from %s response, attempting fallback", response.provider)
        return _fallback_parse(response.content, source)

    if not isinstance(data, dict):
        logger.warning("Expected JSON object, got %s", type(data).__name__)
        return []

    findings_data = data.get("findings", [])
    if not isinstance(findings_data, list):
        logger.warning("Expected 'findings' to be an array")
        return []

    findings = []
    for item in findings_data:
        try:
            finding = Finding(
                category=_normalize_category(item.get("category", "BUG")),
                severity=_normalize_severity(item.get("severity", "MEDIUM")),
                title=str(item.get("title", "Untitled finding")),
                description=str(item.get("description", "")),
                file_path=str(item.get("file_path", "")),
                line_start=int(item.get("line_start", 0)),
                line_end=item.get("line_end"),
                suggestion=item.get("suggestion"),
                source=source,
                cwe_id=item.get("cwe_id"),
            )
            findings.append(finding)
        except (ValueError, TypeError) as e:
            logger.warning("Skipping malformed finding: %s", e)
            continue

    return findings


def parse_merge_prediction_response(response: AIResponse) -> dict:
    """Parse an LLM response for merge prediction.

    Returns the parsed JSON dict with semantic_risks, overall_risk, summary.
    """
    raw = _extract_json(response.content)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        logger.warning("Failed to parse merge prediction JSON")

    return {"semantic_risks": [], "overall_risk": "LOW", "summary": "Could not parse AI response."}


def parse_doc_generation_response(response: AIResponse) -> dict:
    """Parse an LLM response for documentation generation.

    Returns the parsed JSON dict with title, content, sections, questions.
    """
    raw = _extract_json(response.content)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        logger.warning("Failed to parse doc generation JSON")

    return {"title": "", "content": response.content, "sections": [], "questions": []}


def _fallback_parse(text: str, source: str) -> list[Finding]:
    """Last-resort regex-based extraction when JSON parsing fails."""
    findings = []

    # Look for patterns like "BUG: <title>" or "SECURITY: <title>"
    pattern = r"(BUG|STYLE|SECURITY|DEPENDENCY|COMPLEXITY)\s*:\s*(.+?)(?:\n|$)"
    for match in re.finditer(pattern, text, re.IGNORECASE):
        category = _normalize_category(match.group(1))
        title = match.group(2).strip()
        findings.append(
            Finding(
                category=category,
                severity=Severity.MEDIUM,
                title=title,
                description=title,
                file_path="",
                line_start=0,
                source=source,
                confidence=0.5,
            )
        )

    return findings
