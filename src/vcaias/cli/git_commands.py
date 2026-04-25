"""Explicit Git command wrappers that VCAIAS augments or passes through."""

from __future__ import annotations

from vcaias.git.passthrough import passthrough


# Commands that VCAIAS explicitly owns (augments with AI).
# All other commands go straight to git via passthrough.
VCAIAS_OWNED_COMMANDS = {"commit", "merge", "scan", "docs", "config"}


def is_vcaias_command(cmd: str) -> bool:
    """Check if a command is handled by VCAIAS (not passed to git)."""
    return cmd in VCAIAS_OWNED_COMMANDS


def run_git_passthrough(args: list[str]) -> int:
    """Run a git command via passthrough and return its exit code."""
    return passthrough(args)
