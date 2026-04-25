"""Rich console output formatting for VCAIAS."""

from __future__ import annotations

from collections import defaultdict

from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

from typing import TYPE_CHECKING

from vcaias.core.findings import AnalysisReport, Finding, Severity

if TYPE_CHECKING:
    from vcaias.core.merge_predictor import MergePrediction, RiskLevel

vcaias_theme = Theme({
    "info": "cyan",
    "success": "green",
    "warning": "yellow",
    "error": "red bold",
    "critical": "red bold reverse",
    "severity.critical": "red bold",
    "severity.high": "red",
    "severity.medium": "yellow",
    "severity.low": "cyan",
    "severity.info": "dim",
    "heading": "bold magenta",
    "muted": "dim",
})

console = Console(theme=vcaias_theme)
error_console = Console(stderr=True, theme=vcaias_theme)

_SEVERITY_STYLES = {
    Severity.CRITICAL: "severity.critical",
    Severity.HIGH: "severity.high",
    Severity.MEDIUM: "severity.medium",
    Severity.LOW: "severity.low",
    Severity.INFO: "severity.info",
}

_SEVERITY_ICONS = {
    Severity.CRITICAL: "!!",
    Severity.HIGH: "!",
    Severity.MEDIUM: "*",
    Severity.LOW: ".",
    Severity.INFO: "i",
}


def print_banner() -> None:
    """Print the VCAIAS welcome banner."""
    console.print(
        Panel(
            "[heading]VCAIAS[/heading] - Version Control AI-Assisted System",
            subtitle=f"v0.1.0",
            border_style="blue",
        )
    )


def print_success(message: str) -> None:
    console.print(f"[success]{message}[/success]")


def print_warning(message: str) -> None:
    console.print(f"[warning]{message}[/warning]")


def print_error(message: str) -> None:
    error_console.print(f"[error]{message}[/error]")


def print_info(message: str) -> None:
    console.print(f"[info]{message}[/info]")


def severity_label(severity: Severity) -> Text:
    """Return a styled severity badge for display."""
    style = _SEVERITY_STYLES.get(severity, "")
    icon = _SEVERITY_ICONS.get(severity, "-")
    return Text(f"{icon} {severity.value}", style=style)


def _line_range(finding: Finding) -> str:
    if finding.line_end and finding.line_end != finding.line_start:
        return f"{finding.line_start}-{finding.line_end}"
    return str(finding.line_start)


def _render_finding_table(findings: list[Finding], title: str) -> Table:
    """Render a Rich table of findings."""
    table = Table(
        title=title,
        title_style="heading",
        show_lines=False,
        expand=True,
        header_style="bold",
    )
    table.add_column("Severity", no_wrap=True, width=14)
    table.add_column("Category", no_wrap=True, width=12)
    table.add_column("Location", no_wrap=True)
    table.add_column("Issue")
    table.add_column("Confidence", justify="right", width=10)
    table.add_column("Source", no_wrap=True, width=16)

    for f in findings:
        table.add_row(
            severity_label(f.severity),
            f.category.value,
            f"{f.file_path}:{_line_range(f)}",
            f.title,
            f"{f.confidence:.2f}",
            f.source or "-",
        )

    return table


def print_analysis_report(
    report: AnalysisReport,
    *,
    show_suggestions: bool = True,
) -> None:
    """Display a full analysis report with Rich formatting."""
    console.print()
    console.print(Rule("[heading]VCAIAS Analysis Report[/heading]"))

    # Summary line
    summary_parts = [
        f"files: [info]{report.files_analyzed}[/info]",
        f"findings: [info]{len(report.findings)}[/info]",
        f"time: [info]{report.analysis_time_ms:.0f}ms[/info]",
    ]
    if report.ai_provider_used:
        summary_parts.append(f"AI provider: [info]{report.ai_provider_used}[/info]")
    else:
        summary_parts.append("AI provider: [muted]none (static-only)[/muted]")

    console.print("  ".join(summary_parts))

    if not report.findings:
        console.print("[success]No findings. You're clear to commit.[/success]")
        return

    # Group findings by severity for presentation
    by_severity: dict[Severity, list[Finding]] = defaultdict(list)
    for f in report.findings:
        by_severity[f.severity].append(f)

    severity_order = [
        Severity.CRITICAL,
        Severity.HIGH,
        Severity.MEDIUM,
        Severity.LOW,
        Severity.INFO,
    ]

    for sev in severity_order:
        group = by_severity.get(sev, [])
        if not group:
            continue
        title = f"{sev.value} ({len(group)})"
        console.print()
        console.print(_render_finding_table(group, title))

    if show_suggestions:
        suggestions = [f for f in report.findings if f.suggestion]
        if suggestions:
            console.print()
            console.print(Rule("[heading]Suggestions[/heading]"))
            for f in suggestions:
                header = Text()
                header.append(f"[{f.severity.value}] ", style=_SEVERITY_STYLES.get(f.severity, ""))
                header.append(f"{f.file_path}:{_line_range(f)} - {f.title}", style="bold")
                console.print(header)
                console.print(f"  {f.suggestion}", style="info")
                console.print()


_RISK_STYLES = {
    "LOW": "success",
    "MEDIUM": "warning",
    "HIGH": "error",
    "CRITICAL": "critical",
}


def _risk_style(risk: "RiskLevel") -> str:
    return _RISK_STYLES.get(risk.value, "info")


def print_merge_prediction(prediction: "MergePrediction") -> None:
    """Display the result of a merge conflict prediction."""
    console.print()
    console.print(Rule("[heading]VCAIAS Merge Prediction[/heading]"))

    source = prediction.source
    target = prediction.target
    divergence = prediction.divergence

    header = (
        f"source: [info]{source.name}[/info] ({source.short_id})   "
        f"target: [info]{target.name}[/info] ({target.short_id})"
    )
    console.print(header)

    stats_parts = [
        f"ahead: [info]{divergence.commits_ahead}[/info]",
        f"behind: [info]{divergence.commits_behind}[/info]",
    ]
    if divergence.days_since_divergence is not None:
        stats_parts.append(
            f"diverged: [info]{divergence.days_since_divergence}[/info] day(s)"
        )
    if prediction.analysis_time_ms:
        stats_parts.append(f"time: [info]{prediction.analysis_time_ms:.0f}ms[/info]")
    if prediction.ai_provider_used:
        stats_parts.append(f"AI: [info]{prediction.ai_provider_used}[/info]")
    else:
        stats_parts.append("AI: [muted]none[/muted]")
    console.print("  ".join(stats_parts))

    # Risk banner
    style = _risk_style(prediction.risk_level)
    console.print()
    console.print(
        Panel(
            f"[{style}]{prediction.risk_level.value}[/{style}] -- {prediction.summary}",
            title="[heading]Risk[/heading]",
            border_style=style if style != "critical" else "red",
        )
    )

    # Textual conflicts
    if prediction.textual_conflicts:
        console.print()
        table = Table(
            title="Textual conflicts",
            title_style="heading",
            show_lines=False,
            expand=True,
            header_style="bold",
        )
        table.add_column("Path", no_wrap=True)
        table.add_column("Kind", no_wrap=True, width=16)
        for conflict in prediction.textual_conflicts:
            table.add_row(conflict.path, conflict.kind)
        console.print(table)

    # Semantic risks
    if prediction.semantic_risks:
        console.print()
        table = Table(
            title="Semantic risks",
            title_style="heading",
            show_lines=False,
            expand=True,
            header_style="bold",
        )
        table.add_column("Severity", no_wrap=True, width=12)
        table.add_column("File", no_wrap=True)
        table.add_column("Issue")
        table.add_column("Source", no_wrap=True, width=20)
        for risk in prediction.semantic_risks:
            risk_style = _risk_style(risk.severity)
            table.add_row(
                Text(risk.severity.value, style=risk_style),
                risk.file_path,
                risk.description,
                risk.source,
            )
        console.print(table)

    # Resolution suggestions
    if prediction.resolution_suggestions:
        console.print()
        console.print(Rule("[heading]Suggestions[/heading]"))
        for suggestion in prediction.resolution_suggestions:
            console.print(f"  - {suggestion}", style="info")

    if prediction.is_clean:
        console.print()
        console.print("[success]No conflicts detected. Merge should be safe.[/success]")


def print_block_summary(
    blocking: list[Finding],
    warnings: list[Finding],
) -> None:
    """Print a compact summary of blocking findings + warnings for the commit prompt."""
    if blocking:
        console.print()
        console.print(
            Panel(
                f"[error]{len(blocking)} blocking finding(s) detected.[/error]\n"
                "Commit aborted. Use --force to override (logged to audit trail).",
                title="[error]COMMIT BLOCKED[/error]",
                border_style="red",
            )
        )
    elif warnings:
        console.print()
        console.print(
            Panel(
                f"[warning]{len(warnings)} non-blocking warning(s).[/warning]\n"
                "Review before proceeding.",
                title="[warning]WARNINGS[/warning]",
                border_style="yellow",
            )
        )
