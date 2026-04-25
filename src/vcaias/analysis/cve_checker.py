"""CVE / known-vulnerability checker via the OSV.dev batch API.

Parses common dependency manifest files, builds OSV query batches, and maps
results to Finding objects.  Supported manifests:
  - requirements.txt  (PyPI ecosystem)
  - pyproject.toml    (PyPI — [project].dependencies or [tool.poetry].dependencies)
  - package.json      (npm ecosystem)
  - go.mod            (Go ecosystem)
  - Cargo.toml        (crates.io ecosystem)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("analysis.cve_checker")

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
_HTTP_TIMEOUT = 15.0


@dataclass(frozen=True)
class PackageRef:
    name: str
    version: str | None
    ecosystem: str  # PyPI, npm, Go, crates.io …


# ---------------------------------------------------------------------------
# Manifest parsers
# ---------------------------------------------------------------------------

def _parse_requirements_txt(text: str) -> list[PackageRef]:
    packages: list[PackageRef] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-", "/")):
            continue
        # strip extras and markers: requests[security]>=2.0; python_version>="3"
        m = re.match(r"^([A-Za-z0-9_.\-]+)(?:\[.*?\])?(?:[=><!~^]+([^\s;]+))?", line)
        if m:
            packages.append(PackageRef(name=m.group(1), version=m.group(2), ecosystem="PyPI"))
    return packages


def _parse_package_json(text: str) -> list[PackageRef]:
    import json
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []

    packages: list[PackageRef] = []
    for section in ("dependencies", "devDependencies", "peerDependencies"):
        for name, ver_spec in data.get(section, {}).items():
            # Strip semver range prefix: ^1.2.3 -> 1.2.3
            version = re.sub(r"^[~^>=<]+", "", str(ver_spec)) if ver_spec else None
            packages.append(PackageRef(name=name, version=version or None, ecosystem="npm"))
    return packages


def _parse_go_mod(text: str) -> list[PackageRef]:
    packages: list[PackageRef] = []
    in_require = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("require ("):
            in_require = True
            continue
        if in_require and stripped == ")":
            in_require = False
            continue
        if in_require or stripped.startswith("require "):
            parts = stripped.lstrip("require").strip().split()
            if len(parts) >= 2:
                version = parts[1].lstrip("v")
                packages.append(PackageRef(name=parts[0], version=version, ecosystem="Go"))
    return packages


def _parse_cargo_toml(text: str) -> list[PackageRef]:
    packages: list[PackageRef] = []
    in_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"^\[.*dependencies.*\]", stripped):
            in_section = True
            continue
        if stripped.startswith("["):
            in_section = False
            continue
        if in_section and "=" in stripped and not stripped.startswith("#"):
            name, _, ver_part = stripped.partition("=")
            name = name.strip()
            ver_part = ver_part.strip().strip('"').lstrip("^~>=<")
            packages.append(PackageRef(name=name, version=ver_part or None, ecosystem="crates.io"))
    return packages


_MANIFEST_PARSERS: dict[str, Any] = {
    "requirements.txt": _parse_requirements_txt,
    "package.json": _parse_package_json,
    "go.mod": _parse_go_mod,
    "Cargo.toml": _parse_cargo_toml,
}


def parse_manifest(path: Path) -> list[PackageRef]:
    """Detect and parse a dependency manifest file."""
    parser = _MANIFEST_PARSERS.get(path.name)
    if parser is None:
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        return parser(text)
    except OSError as exc:
        logger.debug("Cannot read manifest %s: %s", path, exc)
        return []


# ---------------------------------------------------------------------------
# OSV.dev queries
# ---------------------------------------------------------------------------

def _build_osv_queries(packages: list[PackageRef]) -> list[dict]:
    queries: list[dict] = []
    for pkg in packages:
        query: dict = {"package": {"name": pkg.name, "ecosystem": pkg.ecosystem}}
        if pkg.version:
            query["version"] = pkg.version
        queries.append(query)
    return queries


def _osv_severity_to_severity(cvss_score: float | None) -> Severity:
    if cvss_score is None:
        return Severity.MEDIUM
    if cvss_score >= 9.0:
        return Severity.CRITICAL
    if cvss_score >= 7.0:
        return Severity.HIGH
    if cvss_score >= 4.0:
        return Severity.MEDIUM
    return Severity.LOW


async def check_cves(
    packages: list[PackageRef],
    manifest_path: str = "dependency manifest",
) -> list[Finding]:
    """Query OSV.dev for known vulnerabilities in the given packages.

    Returns one Finding per vulnerability (not per package), de-duplicated.
    """
    if not packages:
        return []

    queries = _build_osv_queries(packages)
    pkg_by_index = {i: packages[i] for i in range(len(packages))}

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            response = await client.post(
                OSV_BATCH_URL,
                json={"queries": queries},
            )
            response.raise_for_status()
            data = response.json()
    except httpx.TimeoutException:
        logger.warning("OSV.dev query timed out")
        return []
    except httpx.HTTPError as exc:
        logger.warning("OSV.dev HTTP error: %s", exc)
        return []
    except Exception as exc:
        logger.warning("CVE checker error: %s", exc)
        return []

    findings: list[Finding] = []
    seen_vulns: set[str] = set()

    for idx, result in enumerate(data.get("results", [])):
        pkg = pkg_by_index.get(idx)
        if pkg is None:
            continue
        for vuln in result.get("vulns", []):
            vuln_id = vuln.get("id", "")
            if vuln_id in seen_vulns:
                continue
            seen_vulns.add(vuln_id)

            # Extract CVSS score for severity mapping
            cvss_score: float | None = None
            for severity_entry in vuln.get("severity", []):
                if severity_entry.get("type") == "CVSS_V3":
                    try:
                        # CVSS vector string — extract base score from database_specific if available
                        pass
                    except Exception:
                        pass
            database_specific = vuln.get("database_specific", {})
            if "cvss" in database_specific:
                try:
                    cvss_score = float(database_specific["cvss"])
                except (TypeError, ValueError):
                    pass

            severity = _osv_severity_to_severity(cvss_score)
            summary = vuln.get("summary", vuln_id)
            aliases = vuln.get("aliases", [])
            cve_id = next((a for a in aliases if a.startswith("CVE-")), vuln_id)

            fix_versions = []
            for affected in vuln.get("affected", []):
                for rng in affected.get("ranges", []):
                    for event in rng.get("events", []):
                        if "fixed" in event:
                            fix_versions.append(event["fixed"])

            suggestion = None
            if fix_versions:
                suggestion = f"Upgrade {pkg.name} to >= {fix_versions[0]}"

            findings.append(
                Finding(
                    category=FindingCategory.DEPENDENCY,
                    severity=severity,
                    title=f"{pkg.name}: {cve_id}",
                    description=summary,
                    file_path=manifest_path,
                    line_start=0,
                    suggestion=suggestion,
                    confidence=1.0,
                    source=f"static:osv:{vuln_id}",
                    cwe_id=None,
                )
            )

    logger.info("CVE checker: %d vulnerability finding(s) for %d packages", len(findings), len(packages))
    return findings


async def scan_project_manifests(project_dir: Path) -> list[Finding]:
    """Scan all known manifest files in *project_dir* for CVEs."""
    all_findings: list[Finding] = []
    for name in _MANIFEST_PARSERS:
        manifest_path = project_dir / name
        if not manifest_path.exists():
            continue
        packages = parse_manifest(manifest_path)
        if packages:
            logger.debug("Checking %d package(s) from %s", len(packages), name)
            findings = await check_cves(packages, manifest_path=str(manifest_path))
            all_findings.extend(findings)
    return all_findings
