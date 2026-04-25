"""Staged file extraction and diff parsing via pygit2."""

from __future__ import annotations

from dataclasses import dataclass, field

import pygit2

from vcaias.git.repository import VcaiasRepo
from vcaias.utils.logging import get_logger

logger = get_logger("git.staging")


@dataclass(frozen=True)
class DiffHunk:
    """A single hunk in a diff."""

    old_start: int
    old_lines: int
    new_start: int
    new_lines: int
    content: str

    @property
    def new_line_range(self) -> tuple[int, int]:
        """Return (start, end) line range in the new file."""
        if self.new_lines == 0:
            return (self.new_start, self.new_start)
        return (self.new_start, self.new_start + self.new_lines - 1)


@dataclass
class StagedFile:
    """A file with staged changes."""

    path: str
    status: str  # "added", "modified", "deleted", "renamed"
    old_path: str | None = None  # for renames
    diff_text: str = ""
    hunks: list[DiffHunk] = field(default_factory=list)
    new_content: bytes | None = None
    size_bytes: int = 0

    @property
    def changed_line_ranges(self) -> list[tuple[int, int]]:
        """Return all changed line ranges in the new file."""
        return [h.new_line_range for h in self.hunks if h.new_lines > 0]

    @property
    def is_deleted(self) -> bool:
        return self.status == "deleted"

    @property
    def is_added(self) -> bool:
        return self.status == "added"


def get_staged_files(repo: VcaiasRepo, context_lines: int = 3) -> list[StagedFile]:
    """Extract all staged files with their diffs from a VcaiasRepo."""
    diff = repo.get_staged_diff()
    if diff is None:
        return []

    staged_files: list[StagedFile] = []

    for patch in diff:
        delta = patch.delta
        status = _status_string(delta.status)
        new_path = delta.new_file.path
        old_path = delta.old_file.path if status == "renamed" else None

        # Extract hunks
        hunks = []
        for hunk in patch.hunks:
            hunks.append(
                DiffHunk(
                    old_start=hunk.old_start,
                    old_lines=hunk.old_lines,
                    new_start=hunk.new_start,
                    new_lines=hunk.new_lines,
                    content="".join(line.content for line in hunk.lines),
                )
            )

        # Full diff text for the patch
        try:
            diff_text = patch.text
        except (UnicodeDecodeError, AttributeError):
            diff_text = ""

        # File content (new version)
        new_content = None
        size = 0
        if status != "deleted":
            new_content = repo.read_file_content(new_path)
            if new_content is not None:
                size = len(new_content)

        staged_files.append(
            StagedFile(
                path=new_path,
                status=status,
                old_path=old_path,
                diff_text=diff_text,
                hunks=hunks,
                new_content=new_content,
                size_bytes=size,
            )
        )

    return staged_files


def _status_string(status: int) -> str:
    """Convert pygit2 delta status code to a human-readable string."""
    mapping = {
        pygit2.GIT_DELTA_ADDED: "added",
        pygit2.GIT_DELTA_MODIFIED: "modified",
        pygit2.GIT_DELTA_DELETED: "deleted",
        pygit2.GIT_DELTA_RENAMED: "renamed",
        pygit2.GIT_DELTA_COPIED: "copied",
        pygit2.GIT_DELTA_TYPECHANGE: "typechange",
    }
    return mapping.get(status, "unknown")


def format_diff_with_context(
    staged_file: StagedFile,
    context_lines: int = 20,
) -> str:
    """Return the diff text, possibly expanded with surrounding context.

    For now returns the existing diff text, but this is the hook point for
    context expansion when we need to give the LLM more surrounding code.
    """
    return staged_file.diff_text
