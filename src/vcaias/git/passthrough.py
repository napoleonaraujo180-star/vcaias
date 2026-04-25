"""Delegate unrecognized commands to the system Git binary."""

from __future__ import annotations

import shutil
import subprocess
import sys

from vcaias.utils.errors import GitError
from vcaias.utils.logging import get_logger

logger = get_logger("git.passthrough")


def find_git_binary() -> str:
    """Locate the system Git binary."""
    git_path = shutil.which("git")
    if git_path is None:
        raise GitError(
            "Git binary not found in PATH. Please install Git and ensure it is on your PATH."
        )
    return git_path


def passthrough(args: list[str]) -> int:
    """Execute a Git command by delegating to the system Git binary.

    Args:
        args: The git subcommand and arguments (e.g., ["status", "--short"]).

    Returns:
        The exit code from the git process.
    """
    git = find_git_binary()
    cmd = [git, *args]
    logger.debug("Passthrough: %s", " ".join(cmd))

    result = subprocess.run(
        cmd,
        stdin=sys.stdin,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    return result.returncode
