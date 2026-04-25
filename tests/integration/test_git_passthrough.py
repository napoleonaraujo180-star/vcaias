"""Integration tests for Git repository wrapper and passthrough."""

from __future__ import annotations

from pathlib import Path

import pygit2
import pytest

from vcaias.git.passthrough import find_git_binary
from vcaias.git.repository import VcaiasRepo
from vcaias.utils.errors import GitError


class TestVcaiasRepo:
    def test_discover_from_workdir(self, tmp_git_repo: pygit2.Repository) -> None:
        workdir = Path(tmp_git_repo.workdir)
        repo = VcaiasRepo.discover(workdir)
        assert repo.workdir == workdir

    def test_discover_from_subdir(self, tmp_git_repo: pygit2.Repository) -> None:
        workdir = Path(tmp_git_repo.workdir)
        subdir = workdir / "subdir"
        subdir.mkdir()
        repo = VcaiasRepo.discover(subdir)
        assert repo.workdir == workdir

    def test_head_commit(self, vcaias_repo: VcaiasRepo) -> None:
        commit = vcaias_repo.head_commit
        assert commit is not None
        assert commit.message == "Initial commit"

    def test_empty_repo_has_no_head(self, tmp_empty_repo: pygit2.Repository) -> None:
        repo = VcaiasRepo(tmp_empty_repo)
        assert repo.is_empty is True
        assert repo.head_commit is None

    def test_head_branch_name(self, vcaias_repo: VcaiasRepo) -> None:
        name = vcaias_repo.head_branch_name
        # pygit2 init creates a default branch (master or main)
        assert name is not None

    def test_branches(self, vcaias_repo: VcaiasRepo) -> None:
        branches = vcaias_repo.branches()
        assert len(branches) >= 1

    def test_staged_files_empty_when_nothing_staged(
        self, vcaias_repo: VcaiasRepo
    ) -> None:
        assert vcaias_repo.get_staged_files() == []

    def test_staged_files_after_add(self, vcaias_repo: VcaiasRepo) -> None:
        # Create a new file and stage it
        new_file = vcaias_repo.workdir / "test.py"
        new_file.write_text("print('hello')\n")

        vcaias_repo.inner.index.add("test.py")
        vcaias_repo.inner.index.write()

        staged = vcaias_repo.get_staged_files()
        assert "test.py" in staged

    def test_has_staged_changes(self, vcaias_repo: VcaiasRepo) -> None:
        assert vcaias_repo.has_staged_changes() is False

        new_file = vcaias_repo.workdir / "test.py"
        new_file.write_text("x = 1\n")
        vcaias_repo.inner.index.add("test.py")
        vcaias_repo.inner.index.write()

        assert vcaias_repo.has_staged_changes() is True

    def test_read_file_content(self, vcaias_repo: VcaiasRepo) -> None:
        new_file = vcaias_repo.workdir / "data.txt"
        new_file.write_text("hello world")
        vcaias_repo.inner.index.add("data.txt")
        vcaias_repo.inner.index.write()

        content = vcaias_repo.read_file_content("data.txt")
        assert content == b"hello world"

    def test_read_file_content_nonexistent(self, vcaias_repo: VcaiasRepo) -> None:
        content = vcaias_repo.read_file_content("nonexistent.txt")
        assert content is None


class TestGitBinary:
    def test_find_git_binary(self) -> None:
        git_path = find_git_binary()
        assert "git" in git_path.lower()
