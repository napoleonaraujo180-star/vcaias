"""Unit tests for ``vcaias.git.branches``."""

from __future__ import annotations

import pygit2
import pytest

from vcaias.git.branches import (
    BranchRef,
    analyze_divergence,
    compute_merge_base,
    current_branch_ref,
    diff_file_between,
    get_file_at_commit,
    resolve_branch,
)
from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import GitError


class TestBranchResolution:
    def test_resolve_current_branch(
        self, vcaias_repo: VcaiasRepo, branch_builder
    ) -> None:
        ref = current_branch_ref(vcaias_repo)
        assert isinstance(ref, BranchRef)
        assert ref.commit_id == str(vcaias_repo.head_commit.id)

    def test_resolve_branch_by_name(
        self, vcaias_repo: VcaiasRepo, branch_builder
    ) -> None:
        branch_builder.create_branch("feature")
        ref = resolve_branch(vcaias_repo, "feature")
        assert ref.name == "feature"
        assert ref.commit_id == str(vcaias_repo.head_commit.id)

    def test_resolve_unknown_branch_raises(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        with pytest.raises(GitError):
            resolve_branch(vcaias_repo, "nonexistent-branch")


class TestMergeBase:
    def test_merge_base_identical_branches(
        self, vcaias_repo: VcaiasRepo, branch_builder
    ) -> None:
        branch_builder.create_branch("other")
        head = str(vcaias_repo.head_commit.id)
        base = compute_merge_base(vcaias_repo, head, head)
        assert base == head

    def test_merge_base_diverged_branches(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        main_tip = branch_builder.write_and_commit(
            "a.py", "def foo():\n    return 1\n", "main edit"
        )
        branch_builder.checkout("feature")
        feature_tip = branch_builder.write_and_commit(
            "b.py", "def bar():\n    return 2\n", "feature edit"
        )

        base = compute_merge_base(repo, str(main_tip), str(feature_tip))
        assert base == initial


class TestDivergence:
    def test_divergence_with_overlap(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        # Modify shared.py on main
        main_tip = branch_builder.write_and_commit(
            "shared.py", "x = 1\n", "main: add shared"
        )
        # Modify same file on feature
        branch_builder.checkout("feature")
        branch_builder.write_and_commit(
            "shared.py", "x = 2\n", "feature: add shared"
        )
        branch_builder.write_and_commit("only_feature.py", "y = 0\n", "feature only")

        source = resolve_branch(repo, "master") if "master" in repo.branches() else resolve_branch(repo, "main")
        target = resolve_branch(repo, "feature")

        divergence = analyze_divergence(repo, source, target)

        assert divergence.merge_base == initial
        assert divergence.commits_ahead == 1
        assert divergence.commits_behind == 2
        assert "shared.py" in divergence.source_files
        assert "shared.py" in divergence.target_files
        assert "only_feature.py" in divergence.target_files
        assert "shared.py" in divergence.overlapping_files
        assert "only_feature.py" not in divergence.overlapping_files

    def test_divergence_fast_forward(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        # Only feature advances
        branch_builder.checkout("feature")
        branch_builder.write_and_commit("f.py", "z = 3\n", "feature advance")

        source_name = "master" if "master" in repo.branches() else "main"
        source = resolve_branch(repo, source_name)
        target = resolve_branch(repo, "feature")
        divergence = analyze_divergence(repo, source, target)

        assert divergence.merge_base == initial
        assert divergence.commits_ahead == 0
        assert divergence.commits_behind == 1
        assert divergence.is_fast_forward


class TestFileAccess:
    def test_get_file_at_commit(
        self, vcaias_repo: VcaiasRepo, branch_builder
    ) -> None:
        initial = str(vcaias_repo.head_commit.id)
        data = get_file_at_commit(vcaias_repo, initial, "README.md")
        assert data is not None
        assert b"Test Repo" in data

    def test_get_missing_file_returns_none(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        initial = str(vcaias_repo.head_commit.id)
        assert get_file_at_commit(vcaias_repo, initial, "does-not-exist.py") is None

    def test_diff_file_between(
        self, tmp_git_repo: pygit2.Repository, branch_builder
    ) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        base = str(tmp_git_repo.head.target)
        tip = branch_builder.write_and_commit("f.py", "a = 1\n", "add f")
        diff_text = diff_file_between(repo, base, str(tip), "f.py")
        assert "+a = 1" in diff_text
