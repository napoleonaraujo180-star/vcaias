"""Branch operations: merge base computation and divergence analysis.

This module provides the low-level branch introspection needed by the
merge conflict predictor. It wraps ``pygit2`` with typed helpers so the
prediction engine can reason about two branches without touching the
libgit2 API directly.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field

import pygit2

from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import GitError
from vcaias.utils.logging import get_logger

logger = get_logger("git.branches")


@dataclass(frozen=True)
class BranchRef:
    """Resolved reference to a branch tip."""

    name: str
    commit_id: str
    short_id: str
    summary: str

    @classmethod
    def from_commit(cls, name: str, commit: pygit2.Commit) -> BranchRef:
        oid = str(commit.id)
        return cls(
            name=name,
            commit_id=oid,
            short_id=oid[:8],
            summary=commit.message.strip().splitlines()[0] if commit.message else "",
        )


@dataclass
class DivergenceInfo:
    """Describes how two branches have diverged from their merge base."""

    source: BranchRef
    target: BranchRef
    merge_base: str | None  # commit id, or None for unrelated histories
    commits_ahead: int  # commits unique to source (not on target)
    commits_behind: int  # commits unique to target (not on source)
    oldest_divergence: datetime.datetime | None = None
    source_files: set[str] = field(default_factory=set)
    target_files: set[str] = field(default_factory=set)

    @property
    def days_since_divergence(self) -> int | None:
        if self.oldest_divergence is None:
            return None
        now = datetime.datetime.now(datetime.timezone.utc)
        return max(0, (now - self.oldest_divergence).days)

    @property
    def overlapping_files(self) -> set[str]:
        return self.source_files & self.target_files

    @property
    def has_unrelated_histories(self) -> bool:
        return self.merge_base is None

    @property
    def is_fast_forward(self) -> bool:
        """True if target is directly ahead of source (or vice versa)."""
        if self.merge_base is None:
            return False
        return self.commits_behind == 0 or self.commits_ahead == 0


def resolve_branch(repo: VcaiasRepo, name: str) -> BranchRef:
    """Resolve a branch name (local or remote) to its current tip."""
    inner = repo.inner

    # Try local branch first, then remote, then any arbitrary ref/revspec.
    branch = inner.branches.get(name)
    if branch is not None:
        commit = branch.peel(pygit2.Commit)
        return BranchRef.from_commit(name, commit)

    # Allow "origin/main" style names
    try:
        obj = inner.revparse_single(name)
        commit = obj.peel(pygit2.Commit)
        return BranchRef.from_commit(name, commit)
    except (KeyError, pygit2.GitError) as e:
        raise GitError(f"Branch or revision not found: {name}") from e


def current_branch_ref(repo: VcaiasRepo) -> BranchRef:
    """Return the BranchRef for the current HEAD (detached HEAD supported)."""
    head_commit = repo.head_commit
    if head_commit is None:
        raise GitError("Repository has no commits yet; cannot resolve current branch")
    name = repo.head_branch_name or "HEAD"
    return BranchRef.from_commit(name, head_commit)


def compute_merge_base(repo: VcaiasRepo, source: str, target: str) -> str | None:
    """Compute the merge base between two commit ids. Returns None if unrelated."""
    inner = repo.inner
    try:
        base = inner.merge_base(pygit2.Oid(hex=source), pygit2.Oid(hex=target))
    except (pygit2.GitError, ValueError) as e:
        logger.debug("merge_base failed for %s/%s: %s", source, target, e)
        return None
    if base is None:
        return None
    return str(base)


def _walk_commits(
    repo: VcaiasRepo,
    tip: str,
    stop: str | None,
) -> list[pygit2.Commit]:
    """Walk commits from ``tip`` until ``stop`` (exclusive) or root."""
    inner = repo.inner
    tip_oid = pygit2.Oid(hex=tip)
    walker = inner.walk(tip_oid, pygit2.GIT_SORT_TIME | pygit2.GIT_SORT_TOPOLOGICAL)
    if stop is not None:
        try:
            walker.hide(pygit2.Oid(hex=stop))
        except (pygit2.GitError, ValueError):
            pass
    return list(walker)


def _changed_files_between(repo: VcaiasRepo, old: str | None, new: str) -> set[str]:
    """Return the set of file paths that differ between two commits/trees.

    When ``old`` is None the changed set is relative to the empty tree (all
    files on the branch).
    """
    inner = repo.inner
    new_commit = inner.get(pygit2.Oid(hex=new))
    if new_commit is None:
        return set()
    new_tree = new_commit.peel(pygit2.Tree)

    if old is None:
        # Everything on ``new``
        paths: set[str] = set()
        _collect_tree_paths(new_tree, "", paths)
        return paths

    old_commit = inner.get(pygit2.Oid(hex=old))
    if old_commit is None:
        return set()
    old_tree = old_commit.peel(pygit2.Tree)

    diff = old_tree.diff_to_tree(new_tree)
    paths = set()
    for patch in diff:
        delta = patch.delta
        if delta.new_file.path:
            paths.add(delta.new_file.path)
        if delta.old_file.path:
            paths.add(delta.old_file.path)
    return paths


def _collect_tree_paths(tree: pygit2.Tree, prefix: str, out: set[str]) -> None:
    """Recursively collect all blob paths under ``tree``."""
    for entry in tree:
        path = f"{prefix}{entry.name}" if not prefix else f"{prefix}/{entry.name}"
        if entry.type_str == "tree":
            subtree = tree / entry.name
            if isinstance(subtree, pygit2.Tree):
                _collect_tree_paths(subtree, path, out)
        else:
            out.add(path)


def analyze_divergence(
    repo: VcaiasRepo,
    source: BranchRef,
    target: BranchRef,
) -> DivergenceInfo:
    """Analyze the divergence between ``source`` and ``target`` branches.

    Produces commit counts, merge base, oldest divergence timestamp, and
    the set of files modified on each side since the merge base.
    """
    merge_base = compute_merge_base(repo, source.commit_id, target.commit_id)

    source_commits = _walk_commits(repo, source.commit_id, merge_base)
    target_commits = _walk_commits(repo, target.commit_id, merge_base)

    # Oldest timestamp across either side
    oldest: datetime.datetime | None = None
    for commit in source_commits + target_commits:
        ts = datetime.datetime.fromtimestamp(
            commit.commit_time, tz=datetime.timezone.utc
        )
        if oldest is None or ts < oldest:
            oldest = ts

    source_files = _changed_files_between(repo, merge_base, source.commit_id)
    target_files = _changed_files_between(repo, merge_base, target.commit_id)

    return DivergenceInfo(
        source=source,
        target=target,
        merge_base=merge_base,
        commits_ahead=len(source_commits),
        commits_behind=len(target_commits),
        oldest_divergence=oldest,
        source_files=source_files,
        target_files=target_files,
    )


def get_file_at_commit(
    repo: VcaiasRepo, commit_id: str | None, path: str
) -> bytes | None:
    """Read a file's bytes at a specific commit. Returns None if missing.

    When ``commit_id`` is None, returns None (caller treats as ``added``).
    """
    if commit_id is None:
        return None
    inner = repo.inner
    try:
        commit = inner.get(pygit2.Oid(hex=commit_id))
    except (pygit2.GitError, ValueError):
        return None
    if commit is None:
        return None
    tree = commit.peel(pygit2.Tree)
    try:
        entry = tree[path]
    except KeyError:
        return None
    blob = inner.get(entry.id)
    if isinstance(blob, pygit2.Blob):
        return blob.data
    return None


def diff_file_between(
    repo: VcaiasRepo,
    base_commit: str | None,
    head_commit: str,
    path: str,
) -> str:
    """Return a unified-diff string for a single file between two commits."""
    inner = repo.inner
    head = inner.get(pygit2.Oid(hex=head_commit))
    if head is None:
        return ""
    head_tree = head.peel(pygit2.Tree)

    if base_commit is None:
        base_tree: pygit2.Tree | None = None
    else:
        base = inner.get(pygit2.Oid(hex=base_commit))
        base_tree = base.peel(pygit2.Tree) if base is not None else None

    if base_tree is None:
        diff = head_tree.diff_to_tree()
    else:
        diff = base_tree.diff_to_tree(head_tree)

    parts: list[str] = []
    for patch in diff:
        delta = patch.delta
        if delta.new_file.path == path or delta.old_file.path == path:
            try:
                parts.append(patch.text or "")
            except (UnicodeDecodeError, AttributeError):
                continue
    return "".join(parts)
