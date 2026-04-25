"""`vcaias commit` interactive command.

Runs the pre-commit analysis pipeline and, depending on the outcome,
either delegates to ``git commit`` or aborts the commit with a summary of
blocking findings.
"""

from __future__ import annotations

import asyncio
from typing import Optional

import typer
from rich.prompt import Prompt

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
from vcaias.cli.git_commands import run_git_passthrough
from vcaias.config.loader import load_config
from vcaias.core.pre_commit import PreCommitPipeline, PreCommitResult
from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import GitError, VcaiasError
from vcaias.utils.logging import get_logger

logger = get_logger("cli.commit")


def run_commit(
    message: Optional[str],
    force: bool,
    skip_ai: bool,
    extra_args: list[str],
) -> int:
    """Entry point for `vcaias commit` invoked from the CLI.

    Returns an integer exit code. Does not raise ``typer.Exit`` itself -
    the caller in ``app.py`` takes care of that.
    """
    try:
        repo = VcaiasRepo.discover()
    except GitError as e:
        print_error(str(e))
        return e.exit_code

    if not repo.has_staged_changes():
        print_warning(
            "No staged changes. Use `git add` or `vcaias add` to stage files first."
        )
        return 1

    config = load_config(project_dir=repo.workdir)

    # Skip AI entirely: direct passthrough (still honours all git flags)
    if skip_ai:
        print_info("AI analysis skipped (--skip-ai). Delegating to git commit.")
        exit_code = _delegate_git_commit(message, extra_args)
        if exit_code == 0:
            _trigger_post_commit_docs(repo, config, [])
        return exit_code

    # Pre-commit analysis disabled via config -> straight passthrough
    if not config.analysis.pre_commit.enabled:
        print_info("Pre-commit analysis disabled in config. Delegating to git commit.")
        exit_code = _delegate_git_commit(message, extra_args)
        if exit_code == 0:
            _trigger_post_commit_docs(repo, config, [])
        return exit_code

    pipeline = PreCommitPipeline(
        repo=repo,
        config=config,
        skip_ai=skip_ai,
    )

    # Run the full async pipeline
    try:
        with console.status("[info]Running pre-commit analysis...[/info]", spinner="dots"):
            result: PreCommitResult = asyncio.run(pipeline.run())
    except VcaiasError as e:
        print_error(f"Pre-commit analysis failed: {e}")
        return e.exit_code
    except Exception as e:
        logger.exception("Unexpected error during pre-commit analysis")
        print_error(f"Unexpected error during pre-commit analysis: {e}")
        return 1

    # Nothing staged (edge case -- we already checked, but be defensive)
    if not result.has_staged_changes:
        print_warning("No staged changes were analyzable.")
        return 1

    # Show what got skipped
    if result.skipped_files:
        console.print(f"[muted]Skipped {len(result.skipped_files)} file(s):[/muted]")
        for s in result.skipped_files:
            console.print(f"  [muted]- {s}[/muted]")

    # Display the full report
    print_analysis_report(result.report)

    # Decide what to do
    if result.should_block:
        print_block_summary(
            result.decision.blocking_findings,
            result.decision.warning_findings,
        )

        if force:
            print_warning(
                "--force specified: overriding block. Proceeding with commit."
            )
            _log_force_override(repo, result)
            exit_code = _delegate_git_commit(message, extra_args)
            if exit_code == 0:
                _trigger_post_commit_docs(repo, config, result.staged_files)
            return exit_code

        print_error("Commit aborted due to blocking findings. Use --force to override.")
        return 1

    # Non-blocking warnings: prompt the user
    if result.has_warnings:
        print_block_summary(
            result.decision.blocking_findings,
            result.decision.warning_findings,
        )
        choice = _prompt_action()
        if choice == "a":
            print_info("Commit aborted by user.")
            return 1
        if choice == "e":
            print_info(
                "Amend selected: staging unchanged. Edit your files, re-run `vcaias commit`."
            )
            return 1
        # "p" -> fall through to commit

    print_success("Pre-commit analysis passed. Committing...")
    exit_code = _delegate_git_commit(message, extra_args)
    if exit_code == 0:
        _trigger_post_commit_docs(repo, config, result.staged_files)
    return exit_code


def _prompt_action() -> str:
    """Interactive choice after warnings: [P]roceed, [E]dit/amend, [A]bort."""
    # Typer/Rich's Prompt handles non-TTY too (returns default)
    try:
        choice = Prompt.ask(
            "[warning]Warnings detected.[/warning] [P]roceed, [E]dit/amend, or [A]bort?",
            choices=["p", "e", "a"],
            default="p",
            show_choices=True,
            show_default=True,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        return "a"
    return choice.lower()


def _delegate_git_commit(message: Optional[str], extra_args: list[str]) -> int:
    """Build the git-commit argv and delegate via passthrough."""
    args = ["commit"]
    if message is not None:
        args.extend(["-m", message])
    args.extend(extra_args)
    return run_git_passthrough(args)


def _trigger_post_commit_docs(
    repo: VcaiasRepo,
    config,
    staged_files,
) -> None:
    """Non-fatal post-commit documentation trigger."""
    try:
        from vcaias.cli.docs_cmd import run_post_commit_docs

        run_post_commit_docs(repo, config, staged_files)
    except Exception as e:
        logger.warning("Post-commit documentation trigger failed: %s", e)


def _log_force_override(repo: VcaiasRepo, result: PreCommitResult) -> None:
    """Append a line to the audit log when a forced commit overrides a block."""
    try:
        audit_dir = repo.workdir / ".vcaias"
        audit_dir.mkdir(parents=True, exist_ok=True)
        audit_path = audit_dir / "audit.log"
        import datetime

        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        blocking_ids = ",".join(f.id for f in result.decision.blocking_findings)
        line = (
            f"{ts} FORCE_COMMIT "
            f"blocked={len(result.decision.blocking_findings)} "
            f"ids={blocking_ids or '-'}\n"
        )
        with audit_path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception as e:
        logger.warning("Could not write audit log: %s", e)
