"""Dry-run merge simulation using ``pygit2.merge_trees``.

The simulator never touches the working directory or the real index -- it
produces an in-memory index describing what the merge *would* look like,
including any textual conflicts, so that the merge predictor can report on
them before the user executes an actual merge.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pygit2

from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import GitError
from vcaias.utils.logging import get_logger

logger = get_logger("git.merge_sim")


@dataclass(frozen=True)
class TextualConflict:
    """A textual (Git-level) merge conflict for a single path."""

    path: str
    ancestor_id: str | None
    ours_id: str | None
    theirs_id: str | None
    # Kind describes the higher-order shape:
    #   "content"   - both sides modified the same lines
    #   "add/add"   - both sides added different content at the same path
    #   "modify/delete" - one side modified, the other deleted
    #   "rename/rename" - both sides renamed to the same destination
    kind: str = "content"

    @property
    def is_delete_modify(self) -> bool:
        return self.kind == "modify/delete"


@dataclass
class MergeSimulation:
    """Outcome of a dry-run merge."""

    source_commit: str
    target_commit: str
    merge_base: str | None
    textual_conflicts: list[TextualConflict] = field(default_factory=list)
    modified_both_sides: set[str] = field(default_factory=set)
    fast_forward: bool = False
    unrelated_histories: bool = False

    @property
    def has_conflicts(self) -> bool:
        return len(self.textual_conflicts) > 0

    @property
    def conflict_count(self) -> int:
        return len(self.textual_conflicts)

    @property
    def files_modified_on_both(self) -> set[str]:
        """Files that were touched on both branches, conflicting or not.

        Useful for semantic-conflict detection: a file that was edited on
        both sides but did not produce a textual conflict may still have a
        semantic conflict that an LLM can spot.
        """
        return self.modified_both_sides


def simulate_merge(
    repo: VcaiasRepo,
    source_commit: str,
    target_commit: str,
    merge_base: str | None,
) -> MergeSimulation:
    """Run a dry-run merge between ``source`` (ours) and ``target`` (theirs).

    ``source`` is the branch we are merging INTO; ``target`` is the branch
    being merged FROM. In the VCAIAS CLI this corresponds to HEAD being
    merged with the argument branch.
    """
    inner = repo.inner

    # Unrelated histories: we cannot produce a merge-trees result.
    if merge_base is None:
        return MergeSimulation(
            source_commit=source_commit,
            target_commit=target_commit,
            merge_base=None,
            unrelated_histories=True,
        )

    # Fast-forward detection: if the base equals one of the tips, no real
    # merge is needed.
    fast_forward = merge_base in (source_commit, target_commit)

    try:
        ancestor = _tree_of(inner, merge_base)
        ours = _tree_of(inner, source_commit)
        theirs = _tree_of(inner, target_commit)
    except GitError:
        raise
    except Exception as e:  # pragma: no cover -- defensive
        raise GitError(f"Failed to load merge trees: {e}") from e

    index = inner.merge_trees(ancestor, ours, theirs)

    conflicts = _extract_conflicts(index)
    modified_both = _modified_on_both_sides(ancestor, ours, theirs)

    return MergeSimulation(
        source_commit=source_commit,
        target_commit=target_commit,
        merge_base=merge_base,
        textual_conflicts=conflicts,
        modified_both_sides=modified_both,
        fast_forward=fast_forward,
        unrelated_histories=False,
    )


def _tree_of(repo: pygit2.Repository, commit_id: str) -> pygit2.Tree:
    """Load the tree for a commit id, raising GitError on failure."""
    try:
        commit = repo.get(pygit2.Oid(hex=commit_id))
    except (pygit2.GitError, ValueError) as e:
        raise GitError(f"Cannot resolve commit {commit_id}: {e}") from e
    if commit is None:
        raise GitError(f"Commit not found: {commit_id}")
    return commit.peel(pygit2.Tree)


def _extract_conflicts(index: pygit2.Index) -> list[TextualConflict]:
    """Convert pygit2's conflict iterator into TextualConflict records."""
    if not index.conflicts:
        return []

    out: list[TextualConflict] = []
    for ancestor, ours, theirs in index.conflicts:
        path = _first_path(ancestor, ours, theirs)
        if path is None:
            continue

        kind = _classify_conflict(ancestor, ours, theirs)
        out.append(
            TextualConflict(
                path=path,
                ancestor_id=str(ancestor.id) if ancestor else None,
                ours_id=str(ours.id) if ours else None,
                theirs_id=str(theirs.id) if theirs else None,
                kind=kind,
            )
        )
    return out


def _first_path(*entries: pygit2.IndexEntry | None) -> str | None:
    for entry in entries:
        if entry is not None and entry.path:
            return entry.path
    return None


def _classify_conflict(
    ancestor: pygit2.IndexEntry | None,
    ours: pygit2.IndexEntry | None,
    theirs: pygit2.IndexEntry | None,
) -> str:
    """Classify the conflict into one of our known shapes."""
    if ancestor is None and ours is not None and theirs is not None:
        return "add/add"
    if ancestor is not None and (ours is None or theirs is None):
        return "modify/delete"
    # Renames produce entries where the ancestor path differs from ours/theirs
    if ours is not None and theirs is not None and ancestor is not None:
        ours_path = ours.path
        theirs_path = theirs.path
        if ours_path != theirs_path:
            return "rename/rename"
    return "content"


def _modified_on_both_sides(
    ancestor: pygit2.Tree,
    ours: pygit2.Tree,
    theirs: pygit2.Tree,
) -> set[str]:
    """Return files touched in both diffs (ancestor->ours and ancestor->theirs).

    This is the seed set for semantic-conflict analysis: an overlap here
    without a textual conflict means the AI still needs to check whether
    the two sides collide at the semantic level.
    """
    ours_diff = ancestor.diff_to_tree(ours)
    theirs_diff = ancestor.diff_to_tree(theirs)

    ours_paths = {patch.delta.new_file.path for patch in ours_diff}
    theirs_paths = {patch.delta.new_file.path for patch in theirs_diff}

    return ours_paths & theirs_paths
