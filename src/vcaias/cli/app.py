"""Root VCAIAS CLI application.

Handles command routing: VCAIAS-owned commands are dispatched to their
respective handlers; everything else is passed through to system git.
"""

from __future__ import annotations

import sys
from typing import Optional

import typer

from vcaias import __version__
from vcaias.cli.formatters import print_banner, print_error
from vcaias.cli.git_commands import is_vcaias_command, run_git_passthrough
from vcaias.utils.errors import VcaiasError
from vcaias.utils.logging import setup_logging

app = typer.Typer(
    name="vcaias",
    help="VCAIAS - Version Control AI-Assisted System. An AI-augmented Git wrapper.",
    add_completion=False,
    no_args_is_help=False,
    invoke_without_command=True,
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)


def version_callback(value: bool) -> None:
    if value:
        print_banner()
        raise typer.Exit()


@app.callback()
def main_callback(
    ctx: typer.Context,
    version: Optional[bool] = typer.Option(
        None,
        "--version",
        "-V",
        help="Show version and exit.",
        callback=version_callback,
        is_eager=True,
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable verbose logging.",
    ),
) -> None:
    """VCAIAS - AI-augmented Git wrapper.

    Any command not handled by VCAIAS is passed through to git.
    """
    setup_logging(verbose=verbose)

    # If no subcommand was invoked, check for passthrough
    if ctx.invoked_subcommand is None:
        args = ctx.args
        if not args:
            # No args at all -> show help
            typer.echo(ctx.get_help())
            raise typer.Exit()

        # Check if the first arg is a VCAIAS command that should have
        # been caught by Typer subcommand routing
        cmd = args[0]
        if not is_vcaias_command(cmd):
            # Pass through to git
            exit_code = run_git_passthrough(args)
            raise typer.Exit(code=exit_code)


# --- VCAIAS-owned commands (stubs for Milestone 1, implemented in later milestones) ---


@app.command()
def commit(
    ctx: typer.Context,
    message: Optional[str] = typer.Option(None, "-m", "--message", help="Commit message."),
    force: bool = typer.Option(False, "--force", help="Force commit, bypassing AI blocks."),
    skip_ai: bool = typer.Option(False, "--skip-ai", help="Skip AI analysis."),
) -> None:
    """Commit staged changes with AI-powered pre-commit analysis."""
    from vcaias.cli.commit import run_commit

    exit_code = run_commit(
        message=message,
        force=force,
        skip_ai=skip_ai,
        extra_args=list(ctx.args),
    )
    raise typer.Exit(code=exit_code)


@app.command()
def merge(
    ctx: typer.Context,
    branch: Optional[str] = typer.Argument(None, help="Branch to merge."),
    predict: bool = typer.Option(False, "--predict", help="Predict merge conflicts only."),
) -> None:
    """Merge a branch with AI-powered conflict prediction."""
    from vcaias.cli.merge import run_merge

    exit_code = run_merge(
        branch=branch,
        predict=predict,
        extra_args=list(ctx.args),
    )
    raise typer.Exit(code=exit_code)


@app.command()
def scan(
    ctx: typer.Context,
    staged: bool = typer.Option(False, "--staged", help="Scan only staged files."),
    full: bool = typer.Option(False, "--full", help="Full repository scan."),
    force: bool = typer.Option(False, "--force", help="Override security block (logged to audit trail)."),
    skip_ai: bool = typer.Option(False, "--skip-ai", help="Skip AI augmentation."),
) -> None:
    """Run security vulnerability scanning on the codebase."""
    from vcaias.cli.scan import run_scan

    exit_code = run_scan(staged=staged, full=full, force=force, skip_ai=skip_ai)
    raise typer.Exit(code=exit_code)


@app.command()
def docs(
    ctx: typer.Context,
    generate: bool = typer.Option(False, "--generate", help="Generate documentation from scratch."),
    update: bool = typer.Option(False, "--update", help="Update existing documentation."),
    scope: Optional[str] = typer.Option(None, "--scope", help="Scope to a specific path or module."),
) -> None:
    """AI-powered documentation generation and update."""
    from vcaias.cli.docs_cmd import run_docs

    exit_code = run_docs(generate=generate, update=update, scope=scope)
    raise typer.Exit(code=exit_code)


@app.command(name="config")
def config_cmd(
    ctx: typer.Context,
    get: Optional[str] = typer.Option(None, "--get", help="Get a config value."),
    set_val: Optional[str] = typer.Option(None, "--set", help="Set a config value (key=value)."),
    show: bool = typer.Option(False, "--show", help="Show full resolved configuration."),
) -> None:
    """View or modify VCAIAS configuration."""
    from vcaias.cli.formatters import console
    from vcaias.config.loader import load_config

    config = load_config()

    if show:
        console.print_json(config.model_dump_json(indent=2))
        raise typer.Exit()

    if get:
        parts = get.split(".")
        obj = config.model_dump()
        for part in parts:
            if isinstance(obj, dict) and part in obj:
                obj = obj[part]
            else:
                print_error(f"Config key not found: {get}")
                raise typer.Exit(code=1)
        console.print(obj)
        raise typer.Exit()

    # No specific action -> show help
    typer.echo(ctx.get_help())


def main() -> None:
    """Entry point for the vcaias CLI."""
    try:
        app()
    except VcaiasError as e:
        print_error(str(e))
        sys.exit(e.exit_code)
