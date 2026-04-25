"""`vcaias merge` command implementation.

Supports two modes:
  * ``--predict``: analyse only, print the prediction, never execute.
  * plain merge: analyse first, then delegate to ``git merge`` (prompting
    the user on HIGH/CRITICAL risk).
"""

from __future__ import annotations

import asyncio
from typing import Optional

from rich.prompt import Confirm

from vcaias.ai.registry import create_registry_from_config
from vcaias.cli.formatters import (
    console,
    print_error,
    print_info,
    print_merge_prediction,
    print_success,
    print_warning,
)
from vcaias.cli.git_commands import run_git_passthrough
from vcaias.config.loader import load_config
from vcaias.core.merge_predictor import MergePrediction, MergePredictor, RiskLevel
from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import GitError, VcaiasError
from vcaias.utils.logging import get_logger

logger = get_logger("cli.merge")


def run_merge(
    branch: Optional[str],
    predict: bool,
    extra_args: list[str],
) -> int:
    """Entry point for ``vcaias merge`` invoked from the CLI.

    Returns an integer exit code.
    """
    if not branch:
        print_error(
            "No branch specified. Usage: vcaias merge [--predict] <branch>"
        )
        return 1

    try:
        repo = VcaiasRepo.discover()
    except GitError as e:
        print_error(str(e))
        return e.exit_code

    config = load_config(project_dir=repo.workdir)

    # Build the registry (graceful if no AI configured)
    registry = None
    if config.ai.enabled:
        try:
            registry = create_registry_from_config(config.ai)
        except Exception as e:
            logger.warning("Could not initialise AI registry: %s", e)
            registry = None

    predictor = MergePredictor(
        repo=repo,
        registry=registry,
        ai_timeout=float(config.ai.timeout_seconds),
        divergence_alert_days=config.merge.divergence_alert_days,
        enable_semantic=config.merge.semantic_analysis,
    )

    try:
        with console.status(
            f"[info]Predicting merge: {branch} ...[/info]", spinner="dots"
        ):
            prediction: MergePrediction = asyncio.run(predictor.predict(branch))
    except GitError as e:
        print_error(str(e))
        return e.exit_code
    except VcaiasError as e:
        print_error(f"Merge prediction failed: {e}")
        return e.exit_code
    except Exception as e:
        logger.exception("Unexpected error during merge prediction")
        print_error(f"Unexpected error during merge prediction: {e}")
        return 1

    print_merge_prediction(prediction)

    if predict:
        return 0 if prediction.risk_level < RiskLevel.HIGH else 2

    # Regular merge: delegate to git after asking for confirmation on risky merges.
    if config.merge.predict_before_merge and prediction.should_prompt_before_merge:
        if not _prompt_continue(prediction):
            print_info("Merge aborted.")
            return 1

    print_info(f"Delegating to git merge {branch} ...")
    args = ["merge", branch, *extra_args]
    exit_code = run_git_passthrough(args)
    if exit_code == 0:
        print_success("Merge completed successfully.")
    return exit_code


def _prompt_continue(prediction: MergePrediction) -> bool:
    """Ask the user whether to proceed with a risky merge."""
    try:
        return Confirm.ask(
            f"[warning]{prediction.risk_level.value} risk merge detected.[/warning] "
            "Proceed anyway?",
            default=False,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        print_warning("Aborted by user.")
        return False
