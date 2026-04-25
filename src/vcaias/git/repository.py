"""VcaiasRepo - wrapper around pygit2.Repository for VCAIAS operations."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pygit2

from vcaias.utils.errors import GitError
from vcaias.utils.logging import get_logger

if TYPE_CHECKING:
    pass

logger = get_logger("git.repository")


class VcaiasRepo:
    """High-level wrapper around pygit2.Repository.

    Provides typed access to common Git operations needed by VCAIAS
    analysis pipelines.
    """

    def __init__(self, repo: pygit2.Repository) -> None:
        self._repo = repo

    @classmethod
    def discover(cls, start_path: Path | None = None) -> VcaiasRepo:
        """Discover and open a Git repository from the given path or cwd."""
        search = str(start_path) if start_path else str(Path.cwd())
        repo_path = pygit2.discover_repository(search)
        if repo_path is None:
            raise GitError(
                f"Not a git repository (or any parent up to mount point): {search}"
            )
        return cls(pygit2.Repository(repo_path))

    @classmethod
    def open(cls, path: Path) -> VcaiasRepo:
        """Open a Git repository at the exact path."""
        try:
            return cls(pygit2.Repository(str(path)))
        except pygit2.GitError as e:
            raise GitError(f"Cannot open repository at {path}: {e}") from e

    @property
    def inner(self) -> pygit2.Repository:
        """Access the underlying pygit2.Repository."""
        return self._repo

    @property
    def workdir(self) -> Path:
        """Return the working directory path."""
        wd = self._repo.workdir
        if wd is None:
            raise GitError("Repository has no working directory (bare repository)")
        return Path(wd)

    @property
    def path(self) -> Path:
        """Return the .git directory path."""
        return Path(self._repo.path)

    @property
    def is_empty(self) -> bool:
        """Check if the repository has no commits."""
        return self._repo.is_empty

    @property
    def is_bare(self) -> bool:
        """Check if this is a bare repository."""
        return self._repo.is_bare

    @property
    def head_commit(self) -> pygit2.Commit | None:
        """Return the HEAD commit, or None if repo is empty."""
        if self._repo.is_empty:
            return None
        try:
            return self._repo.head.peel(pygit2.Commit)
        except pygit2.GitError:
            return None

    @property
    def head_branch_name(self) -> str | None:
        """Return the current branch name, or None if detached HEAD."""
        if self._repo.head_is_detached:
            return None
        try:
            ref = self._repo.head.name
            return ref.removeprefix("refs/heads/")
        except pygit2.GitError:
            return None

    def branches(self, local_only: bool = True) -> list[str]:
        """List branch names."""
        if local_only:
            return list(self._repo.branches.local)
        return list(self._repo.branches)

    def get_staged_diff(self) -> pygit2.Diff | None:
        """Return the diff of staged changes (index vs HEAD).

        For an empty repository, returns the diff of the index vs an empty tree.
        """
        if self._repo.is_empty:
            empty_tree = self._repo.TreeBuilder().write()
            tree = self._repo.get(empty_tree)
            return self._repo.index.diff_to_tree(tree)

        head_tree = self._repo.head.peel(pygit2.Tree)
        return self._repo.index.diff_to_tree(head_tree)

    def get_staged_files(self) -> list[str]:
        """Return list of file paths that are staged."""
        diff = self.get_staged_diff()
        if diff is None:
            return []
        return [patch.delta.new_file.path for patch in diff]

    def has_staged_changes(self) -> bool:
        """Check if there are any staged changes."""
        diff = self.get_staged_diff()
        return diff is not None and len(diff) > 0

    def read_file_content(self, path: str) -> bytes | None:
        """Read a file's content from the current index (staged version)."""
        try:
            self._repo.index.read()
            entry = self._repo.index[path]
            blob = self._repo.get(entry.id)
            if isinstance(blob, pygit2.Blob):
                return blob.data
        except (KeyError, pygit2.GitError):
            pass
        return None
