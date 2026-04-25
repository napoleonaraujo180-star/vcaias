"""Semgrep runner for multi-language OWASP and secrets pattern scanning.

Calls semgrep via subprocess with JSON output.  Semgrep is optional; if it
is not installed an empty result is returned silently.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("analysis.semgrep")

_DEFAULT_RULESETS = ["p/owasp-top-ten", "p/secrets"]

_SEVERITY_MAP: dict[str, Severity] = {
    "ERROR": Severity.HIGH,
    "WARNING": Severity.MEDIUM,
    "INFO": Severity.LOW,
}


def is_semgrep_available() -> bool:
    try:
        r = subprocess.run(["semgrep", "--version"], capture_output=True, timeout=10)
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def run_semgrep(
    file_path: str,
    content: bytes | None = None,
    *,
    rulesets: list[str] | None = None,
    extra_config_paths: list[str] | None = None,
) -> list[Finding]:
    """Run Semgrep against a single file.

    When *content* is given it is written to a temp file so staged bytes can
    be scanned.  *extra_config_paths* allows project-level semgrep YAML files
    to be appended alongside the default rulesets.
    """
    if not is_semgrep_available():
        logger.debug("Semgrep not available, skipping")
        return []

    active_rulesets = rulesets if rulesets is not None else _DEFAULT_RULESETS
    tmp_path: Path | None = None
    target: str

    if content is not None:
        suffix = Path(file_path).suffix or ".txt"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False, mode="wb") as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        target = str(tmp_path)
    else:
        target = file_path

    try:
        cmd = ["semgrep", "--json", "--no-git-ignore", "--quiet"]
        for rs in active_rulesets:
            cmd += ["--config", rs]
        for cp in (extra_config_paths or []):
            cmd += ["--config", cp]
        cmd.append(target)

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        # Exit 0 = clean, 1 = findings found, 2+ = error
        if result.returncode >= 2:
            logger.warning("Semgrep error (exit %d): %s", result.returncode, result.stderr[:200])
            return []
        if not result.stdout.strip():
            return []
        return _parse(result.stdout, file_path)
    except subprocess.TimeoutExpired:
        logger.warning("Semgrep timed out on %s", file_path)
        return []
    except json.JSONDecodeError as exc:
        logger.warning("Semgrep JSON parse error: %s", exc)
        return []
    except Exception as exc:
        logger.warning("Semgrep runner error: %s", exc)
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

    for match in data.get("results", []):
        extra = match.get("extra", {})
        severity = _SEVERITY_MAP.get(extra.get("severity", "WARNING").upper(), Severity.MEDIUM)

        meta = extra.get("metadata", {})
        cwe = meta.get("cwe")
        if isinstance(cwe, list):
            cwe = cwe[0] if cwe else None

        check_id = match.get("check_id", "")
        start_line = match.get("start", {}).get("line", 0)
        end_line = match.get("end", {}).get("line", start_line)
        fix = extra.get("fix") or None

        findings.append(
            Finding(
                category=FindingCategory.SECURITY,
                severity=severity,
                title=check_id.split(".")[-1] if check_id else "semgrep finding",
                description=extra.get("message", ""),
                file_path=original_path,
                line_start=start_line,
                line_end=end_line if end_line != start_line else None,
                suggestion=fix,
                confidence=0.8,
                source=f"static:semgrep:{check_id}",
                cwe_id=str(cwe) if cwe else None,
            )
        )

    logger.debug("Semgrep: %d finding(s) in %s", len(findings), original_path)
    return findings
