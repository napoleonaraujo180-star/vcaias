"""`vcaias scan` — standalone security vulnerability scanner.

Two modes:
  --staged   Scan only staged files (useful before committing).
  --full     Scan all tracked files in the working tree.
  (default)  Same as --staged if there are staged changes, else --full.

Findings are displayed via the shared Rich formatters.  CRITICAL findings
block with exit code 1 unless --force is passed; the override is recorded
in .vcaias/audit.log.
"""

from __future__ import annotations

import asyncio
import datetime
from pathlib import Path
from typing import Optional

import typer

from vcaias.cli.formatters import (
    console,
    error_console,
    print_analysis_report,
    print_block_summary,
    print_error,
    print_info,
    print_success,
    print_warning,
)
from vcaias.config.loader import load_config
from vcaias.core.security_scanner import SecurityScanner
from vcaias.core.severity import evaluate_blocking
from vcaias.git.repository import VcaiasRepo
from vcaias.git.staging import get_staged_files
from vcaias.utils.errors import GitError, VcaiasError
from vcaias.utils.logging import get_logger

logger = get_logger("cli.scan")


def run_scan(
    staged: bool,
    full: bool,
    force: bool,
    skip_ai: bool,
) -> int:
    """Entry point for `vcaias scan`.  Returns an integer exit code."""
    try:
        repo = VcaiasRepo.discover()
    except GitError as exc:
        print_error(str(exc))
        return exc.exit_code

    config = load_config(project_dir=repo.workdir)

    if not config.security.enabled:
        print_info("Security scanning disabled in config.")
        return 0

    # Determine which files to scan
    files: list[tuple[str, bytes | None]]
    scan_label: str

    has_staged = repo.has_staged_changes()
    do_staged = staged or (not full and has_staged)
    do_full = full or (not staged and not has_staged)

    if do_staged and not full:
        staged_files = get_staged_files(repo)
        if not staged_files:
            print_warning("No staged files to scan.")
            return 0
        files = [
            (sf.path, sf.new_content)
            for sf in staged_files
            if not sf.is_deleted
        ]
        scan_label = f"staged ({len(files)} file(s))"
    else:
        # Full scan: collect all text files tracked by git
        files = _collect_full_scan_files(repo)
        scan_label = f"full repository ({len(files)} file(s))"

    if not files:
        print_info("No scannable files found.")
        return 0

    print_info(f"Security scan: {scan_label}")

    # Build scanner
    registry = None
    if not skip_ai and config.security.ai_augmentation:
        try:
            from vcaias.ai.registry import ProviderRegistry
            registry = ProviderRegistry.from_config(config.ai)
        except Exception as exc:
            logger.debug("Could not build AI registry: %s", exc)

    scanner = SecurityScanner(
        config=config.security,
        registry=registry,
        project_dir=repo.workdir,
        ai_timeout=float(config.ai.timeout_seconds),
    )

    try:
        with console.status("[info]Running security scan...[/info]", spinner="dots"):
            scan_result = asyncio.run(scanner.scan_files(files))
    except VcaiasError as exc:
        print_error(f"Security scan failed: {exc}")
        return exc.exit_code
    except Exception as exc:
        logger.exception("Unexpected error during security scan")
        print_error(f"Unexpected error: {exc}")
        return 1

    # Display
    print_analysis_report(scan_result.report)

    if scan_result.cve_findings:
        print_info(f"CVE findings: {len(scan_result.cve_findings)} known vulnerabilities in dependencies.")
    if scan_result.license_findings:
        print_info(f"License findings: {len(scan_result.license_findings)} license compliance issue(s).")

    # Blocking logic
    decision = evaluate_blocking(
        scan_result.report,
        severity_threshold=config.analysis.pre_commit.severity_threshold,
        block_on_critical_security=config.security.block_on_critical,
    )

    if decision.blocked:
        print_block_summary(decision.blocking_findings, decision.warning_findings)

        if force:
            print_warning("--force specified: overriding security block.")
            _write_audit_log(repo, scan_result, forced=True)
            return 0

        print_error("Scan blocked due to critical findings. Use --force to override.")
        _write_audit_log(repo, scan_result, forced=False)
        return 1

    if decision.warning_findings:
        print_block_summary([], decision.warning_findings)

    print_success(
        f"Security scan complete: {len(scan_result.report.findings)} finding(s) "
        f"in {scan_result.scan_time_ms:.0f}ms."
    )
    return 0


def _collect_full_scan_files(repo: VcaiasRepo) -> list[tuple[str, bytes | None]]:
    """Return (path, None) for all non-binary tracked files in the working tree."""
    import subprocess

    try:
        result = subprocess.run(
            ["git", "ls-files"],
            capture_output=True,
            text=True,
            cwd=str(repo.workdir),
            timeout=15,
        )
        if result.returncode != 0:
            return []
        paths = [p.strip() for p in result.stdout.splitlines() if p.strip()]
    except Exception as exc:
        logger.warning("git ls-files failed: %s", exc)
        return []

    scannable: list[tuple[str, bytes | None]] = []
    skip_extensions = {
        ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
        ".woff", ".woff2", ".ttf", ".eot",
        ".zip", ".tar", ".gz", ".bz2",
        ".exe", ".dll", ".so", ".dylib",
        ".pdf", ".lock",
    }
    for rel_path in paths:
        if Path(rel_path).suffix.lower() in skip_extensions:
            continue
        scannable.append((rel_path, None))

    return scannable


def _write_audit_log(repo: VcaiasRepo, scan_result, *, forced: bool) -> None:
    try:
        audit_dir = repo.workdir / ".vcaias"
        audit_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        action = "FORCE_SCAN_OVERRIDE" if forced else "SCAN_BLOCKED"
        critical_count = scan_result.report.critical_count
        line = (
            f"{ts} {action} "
            f"critical={critical_count} "
            f"total={len(scan_result.report.findings)}\n"
        )
        with (audit_dir / "audit.log").open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception as exc:
        logger.warning("Could not write audit log: %s", exc)
