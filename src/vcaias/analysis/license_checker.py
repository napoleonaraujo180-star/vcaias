"""Dependency license compliance checker.

Reads installed package metadata (pip) or package.json (npm) to determine
each dependency's SPDX license identifier, then flags any that are not in
the user's ``security.allowed_licenses`` list.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.utils.logging import get_logger

logger = get_logger("analysis.license_checker")

# License identifiers that map to "no known open-source license" patterns
_UNKNOWN_LICENSE_ALIASES = {"UNKNOWN", "PROPRIETARY", ""}


def _get_pip_licenses() -> dict[str, str]:
    """Return {package_name: spdx_license} via `pip show`-style inspection.

    Uses `pip list --format=json` + `importlib.metadata` for speed.
    """
    try:
        result = subprocess.run(
            ["pip", "list", "--format=json"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode != 0:
            return {}
        packages = json.loads(result.stdout)
    except Exception as exc:
        logger.debug("pip list failed: %s", exc)
        return {}

    import importlib.metadata as importlib_meta

    pkg_licenses: dict[str, str] = {}
    for pkg in packages:
        name = pkg.get("name", "")
        try:
            meta = importlib_meta.metadata(name)
            license_id = (meta.get("License") or meta.get("License-Expression") or "UNKNOWN").strip()
        except importlib_meta.PackageNotFoundError:
            license_id = "UNKNOWN"
        pkg_licenses[name] = license_id

    return pkg_licenses


def _get_npm_licenses(project_dir: Path) -> dict[str, str]:
    """Return {package_name: license} from node_modules package.json files."""
    node_modules = project_dir / "node_modules"
    if not node_modules.is_dir():
        return {}

    pkg_licenses: dict[str, str] = {}
    for pkg_dir in node_modules.iterdir():
        if pkg_dir.name.startswith("."):
            continue
        pkg_json = pkg_dir / "package.json"
        if not pkg_json.exists():
            continue
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
            license_val = data.get("license", "UNKNOWN")
            if isinstance(license_val, dict):
                license_val = license_val.get("type", "UNKNOWN")
            pkg_licenses[pkg_dir.name] = str(license_val)
        except Exception:
            pass

    return pkg_licenses


def check_licenses(
    project_dir: Path,
    allowed_licenses: list[str],
    *,
    check_pip: bool = True,
    check_npm: bool = True,
) -> list[Finding]:
    """Return findings for any dependency whose license is not in *allowed_licenses*."""
    allowed_upper = {lic.upper() for lic in allowed_licenses}
    findings: list[Finding] = []

    all_packages: dict[str, str] = {}

    if check_pip:
        all_packages.update(_get_pip_licenses())

    if check_npm:
        all_packages.update(_get_npm_licenses(project_dir))

    for pkg_name, license_id in all_packages.items():
        normalized = license_id.upper().strip()

        if normalized in _UNKNOWN_LICENSE_ALIASES:
            findings.append(
                Finding(
                    category=FindingCategory.DEPENDENCY,
                    severity=Severity.LOW,
                    title=f"Unknown license: {pkg_name}",
                    description=f"Package '{pkg_name}' has no detectable license.",
                    file_path=str(project_dir),
                    line_start=0,
                    suggestion="Verify the license manually before distributing.",
                    confidence=0.6,
                    source="static:license_checker",
                )
            )
        elif normalized not in allowed_upper:
            findings.append(
                Finding(
                    category=FindingCategory.DEPENDENCY,
                    severity=Severity.MEDIUM,
                    title=f"License not allowed: {pkg_name} ({license_id})",
                    description=(
                        f"Package '{pkg_name}' uses license '{license_id}' which is not in "
                        f"the allowed list: {', '.join(sorted(allowed_licenses))}."
                    ),
                    file_path=str(project_dir),
                    line_start=0,
                    suggestion=(
                        f"Replace '{pkg_name}' with a compatible alternative, or add "
                        f"'{license_id}' to security.allowed_licenses in .vcaias.yml."
                    ),
                    confidence=0.85,
                    source="static:license_checker",
                )
            )

    logger.info("License checker: %d finding(s) across %d package(s)", len(findings), len(all_packages))
    return findings
