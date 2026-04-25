"""Bandit security analysis runner for Python files.

Invokes bandit via subprocess with JSON output.  Bandit exits 1 when it
finds issues (normal), so we treat exit codes 0 and 1 as success.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("analysis.bandit")

_SEVERITY_MAP: dict[str, Severity] = {
    "HIGH": Severity.HIGH,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
    "UNDEFINED": Severity.INFO,
}

_CONFIDENCE_MAP: dict[str, float] = {
    "HIGH": 0.9,
    "MEDIUM": 0.7,
    "LOW": 0.5,
    "UNDEFINED": 0.4,
}


def is_bandit_available() -> bool:
    try:
        r = subprocess.run(["bandit", "--version"], capture_output=True, timeout=5)
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def run_bandit(
    file_path: str,
    content: bytes | None = None,
) -> list[Finding]:
    """Run Bandit on one Python file.

    When *content* is given the bytes are written to a temp file so
    in-memory staged content can be scanned without touching disk state.
    """
    if not is_bandit_available():
        logger.debug("Bandit not available, skipping")
        return []

    tmp_path: Path | None = None
    target: str

    if content is not None:
        with tempfile.NamedTemporaryFile(suffix=".py", delete=False, mode="wb") as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        target = str(tmp_path)
    else:
        target = file_path

    try:
        result = subprocess.run(
            ["bandit", "-f", "json", "-q", target],
            capture_output=True,
            text=True,
            timeout=30,
        )
        # Exit 1 = findings found; that is normal
        if result.returncode not in (0, 1):
            logger.warning("Bandit unexpected exit %d", result.returncode)
            return []
        if not result.stdout.strip():
            return []
        return _parse(result.stdout, file_path)
    except subprocess.TimeoutExpired:
        logger.warning("Bandit timed out on %s", file_path)
        return []
    except json.JSONDecodeError as exc:
        logger.warning("Bandit JSON parse error: %s", exc)
        return []
    except Exception as exc:
        logger.warning("Bandit runner error: %s", exc)
        return []
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _parse(json_text: str, original_path: str) -> list[Finding]:
    data = json.loads(json_text)
    findings: list[Finding] = []

    for issue in data.get("results", []):
        severity = _SEVERITY_MAP.get(issue.get("issue_severity", "").upper(), Severity.MEDIUM)
        confidence = _CONFIDENCE_MAP.get(issue.get("issue_confidence", "").upper(), 0.7)

        line_range = issue.get("line_range", [])
        line_end = line_range[-1] if len(line_range) > 1 else None

        cwe_info = issue.get("issue_cwe", {})
        cwe_id = str(cwe_info.get("id")) if isinstance(cwe_info, dict) and cwe_info.get("id") else None

        findings.append(
            Finding(
                category=FindingCategory.SECURITY,
                severity=severity,
                title=issue.get("test_name", "bandit finding"),
                description=issue.get("issue_text", ""),
                file_path=original_path,
                line_start=issue.get("line_number", 0),
                line_end=line_end,
                confidence=confidence,
                source=f"static:bandit:{issue.get('test_id', '')}",
                cwe_id=cwe_id,
            )
        )

    logger.debug("Bandit: %d finding(s) in %s", len(findings), original_path)
    return findings
