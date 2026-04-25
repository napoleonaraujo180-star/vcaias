"""`vcaias docs` command handler.

Manages standalone documentation generation and the post-commit auto-trigger.
"""

from __future__ import annotations

import asyncio
import difflib
from pathlib import Path
from typing import Optional

import typer
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.syntax import Syntax

from vcaias.cli.formatters import (
    console,
    print_error,
    print_info,
    print_success,
    print_warning,
)
from vcaias.config.loader import load_config
from vcaias.config.schema import VcaiasConfig
from vcaias.core.doc_generator import DocGenerationResult, DocGenerator, DocTrigger
from vcaias.git.repository import VcaiasRepo
from vcaias.git.staging import StagedFile
from vcaias.utils.errors import GitError, VcaiasError
from vcaias.utils.logging import get_logger

logger = get_logger("cli.docs")

_TRIGGER_LABELS = {
    DocTrigger.NEW_PROJECT: "new project",
    DocTrigger.NEW_FEATURE: "new feature",
    DocTrigger.MANUAL_GENERATE: "generate",
    DocTrigger.MANUAL_UPDATE: "update",
}


def run_docs(
    generate: bool,
    update: bool,
    scope: Optional[str],
) -> int:
    """Entry point for `vcaias docs` from the CLI."""
    try:
        repo = VcaiasRepo.discover()
    except GitError as e:
        print_error(str(e))
        return e.exit_code

    config = load_config(project_dir=repo.workdir)

    if not config.docs.enabled:
        print_warning("Documentation generation is disabled in config (docs.enabled: false).")
        return 0

    update_only = update and not generate
    generator = DocGenerator(repo=repo, config=config)

    try:
        with console.status("[info]Analyzing codebase for documentation...[/info]", spinner="dots"):
            result = asyncio.run(
                generator.generate_standalone(scope=scope, update_only=update_only)
            )
    except VcaiasError as e:
        print_error(str(e))
        return e.exit_code
    except Exception as e:
        logger.exception("Unexpected error during documentation generation")
        print_error(f"Documentation generation failed: {e}")
        return 1

    if result is None:
        print_warning("Documentation generation skipped (AI unavailable or disabled).")
        return 0

    return _handle_result(result, config, repo)


def run_post_commit_docs(
    repo: VcaiasRepo,
    config: VcaiasConfig,
    staged_files: list[StagedFile],
) -> None:
    """Post-commit hook: trigger documentation if conditions are met.

    Called from cli/commit.py after a successful git commit.
    Failures are non-fatal — they are logged and printed as warnings only.
    """
    if not config.docs.enabled or not config.docs.auto_generate_on_commit:
        return

    generator = DocGenerator(repo=repo, config=config)

    try:
        with console.status("[info]Checking if documentation update needed...[/info]", spinner="dots"):
            result = asyncio.run(generator.analyze_post_commit(staged_files))
    except Exception as e:
        logger.warning("Post-commit doc generation failed: %s", e)
        print_warning(f"Post-commit documentation check failed: {e}")
        return

    if result is None:
        return

    _handle_result(result, config, repo)


# --- Internal UI flow --------------------------------------------------------


def _handle_result(
    result: DocGenerationResult,
    config: VcaiasConfig,
    repo: VcaiasRepo,
) -> int:
    """Present the generated docs to the user and handle accept/edit/skip."""
    label = _TRIGGER_LABELS.get(result.trigger, result.trigger)
    console.print()
    console.print(Rule(f"[heading]VCAIAS Documentation — {label}[/heading]"))

    if result.ai_provider_used:
        print_info(f"Generated via {result.ai_provider_used}")

    if not result.has_content:
        print_warning("AI returned empty documentation. Nothing to write.")
        return 0

    # Interactive context Q&A before accepting
    user_answers: dict[str, str] = {}
    if config.docs.ask_context_questions and result.pending_questions:
        questions = result.pending_questions[: config.docs.max_questions]
        print_info(
            f"The AI has {len(questions)} question(s) to improve the documentation."
        )
        for q_item in questions:
            question_text = q_item.get("question", "")
            reason = q_item.get("reason", "")
            if reason:
                console.print(f"[muted]  ({reason})[/muted]")
            try:
                answer = Prompt.ask(
                    f"[info]{question_text}[/info] (Enter to skip)",
                    default="",
                    console=console,
                )
            except (EOFError, KeyboardInterrupt):
                break
            if answer.strip():
                user_answers[question_text] = answer.strip()

        # Re-generate with answers if the user provided any
        if user_answers:
            generator = DocGenerator(
                repo=repo,
                config=config,
            )
            try:
                with console.status("[info]Re-generating with your answers...[/info]", spinner="dots"):
                    updated = asyncio.run(
                        generator._generate(
                            result.trigger,
                            user_answers=user_answers,
                        )
                    )
                if updated and updated.has_content:
                    result = updated
            except Exception as e:
                logger.warning("Re-generation with answers failed: %s", e)

    # Show preview
    _show_preview(result)

    # Prompt user
    choice = _prompt_doc_action()
    if choice == "s":
        print_info("Documentation skipped.")
        return 0

    if choice == "e":
        _open_in_editor(result)
        return 0

    # Accept: write docs to disk
    _write_docs(result)

    # Optionally auto-commit
    if config.docs.auto_commit_docs:
        _auto_commit_docs(result, repo)
    else:
        _prompt_commit_docs(result, repo)

    return 0


def _show_preview(result: DocGenerationResult) -> None:
    """Display a Rich preview of the generated documentation."""
    markdown = result.full_markdown

    console.print()
    if result.is_update and result.existing_content:
        # Show a diff preview
        console.print(Rule("[heading]Documentation Diff[/heading]"))
        diff_lines = list(
            difflib.unified_diff(
                result.existing_content.splitlines(keepends=True),
                markdown.splitlines(keepends=True),
                fromfile=str(result.target_path),
                tofile=str(result.target_path) + " (generated)",
                n=3,
            )
        )
        if diff_lines:
            diff_text = "".join(diff_lines[:100])  # cap for readability
            console.print(Syntax(diff_text, "diff", theme="monokai", line_numbers=False))
        else:
            console.print("[muted]No changes detected.[/muted]")
    else:
        console.print(Rule("[heading]Generated Documentation[/heading]"))
        # Show first 60 lines as a preview
        preview_lines = markdown.splitlines()[:60]
        preview = "\n".join(preview_lines)
        if len(markdown.splitlines()) > 60:
            preview += "\n\n[muted]... (truncated for preview)[/muted]"
        console.print(
            Panel(
                Syntax(preview, "markdown", theme="monokai", line_numbers=False),
                title=result.title or "Documentation",
                border_style="blue",
            )
        )


def _prompt_doc_action() -> str:
    """Prompt the user: [A]ccept, [E]dit, or [S]kip."""
    try:
        choice = Prompt.ask(
            "\n[A]ccept and write, [E]dit in editor, or [S]kip?",
            choices=["a", "e", "s"],
            default="a",
            show_choices=True,
            show_default=True,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        return "s"
    return choice.lower()


def _write_docs(result: DocGenerationResult) -> None:
    """Write generated docs to the target file."""
    try:
        result.target_path.parent.mkdir(parents=True, exist_ok=True)
        result.target_path.write_text(result.full_markdown, encoding="utf-8")
        print_success(f"Documentation written to {result.target_path}")
    except OSError as e:
        print_error(f"Failed to write documentation: {e}")


def _open_in_editor(result: DocGenerationResult) -> None:
    """Write the generated content to the target file and open the system editor."""
    import os
    import subprocess

    _write_docs(result)
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "notepad"
    try:
        subprocess.run([editor, str(result.target_path)], check=False)
    except FileNotFoundError:
        print_warning(f"Editor '{editor}' not found. File written — open it manually.")


def _auto_commit_docs(result: DocGenerationResult, repo: VcaiasRepo) -> None:
    """Stage and commit the generated documentation automatically."""
    from vcaias.cli.git_commands import run_git_passthrough

    rel = result.target_path.relative_to(repo.workdir)
    run_git_passthrough(["add", str(rel)])
    msg = f"docs: auto-generated documentation for {result.target_path.stem}"
    exit_code = run_git_passthrough(["commit", "-m", msg])
    if exit_code == 0:
        print_success(f"Documentation committed: {msg}")
    else:
        print_warning("Could not auto-commit documentation. Stage and commit manually.")


def _prompt_commit_docs(result: DocGenerationResult, repo: VcaiasRepo) -> None:
    """Ask the user if they want to commit the documentation."""
    try:
        choice = Prompt.ask(
            "Commit documentation now?",
            choices=["y", "n"],
            default="n",
            show_choices=True,
            show_default=True,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        return

    if choice.lower() == "y":
        _auto_commit_docs(result, repo)
