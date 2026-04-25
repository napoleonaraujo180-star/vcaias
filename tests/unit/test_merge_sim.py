"""Unit tests for ``vcaias.git.merge_sim``."""

from __future__ import annotations

import pygit2

from vcaias.git.branches import compute_merge_base
from vcaias.git.merge_sim import simulate_merge
from vcaias.git.repository import VcaiasRepo


def _setup_diverged(tmp_repo, builder) -> tuple[VcaiasRepo, str, str, str]:
    """Create two branches with at least one shared file. Returns (repo, src, tgt, base)."""
    repo = VcaiasRepo(tmp_repo)
    initial = str(tmp_repo.head.target)
    builder.create_branch("feature", at=pygit2.Oid(hex=initial))

    main_tip = builder.write_and_commit(
        "shared.py", "def do():\n    return 1\n", "main edit"
    )
    builder.checkout("feature")
    feature_tip = builder.write_and_commit(
        "shared.py", "def do():\n    return 2\n", "feature edit"
    )
    base = compute_merge_base(repo, str(main_tip), str(feature_tip))
    return repo, str(main_tip), str(feature_tip), base  # type: ignore[return-value]


class TestSimulateMerge:
    def test_textual_conflict(self, tmp_git_repo, branch_builder) -> None:
        repo, src, tgt, base = _setup_diverged(tmp_git_repo, branch_builder)
        simulation = simulate_merge(repo, src, tgt, base)
        assert simulation.has_conflicts
        assert simulation.conflict_count >= 1
        assert any(c.path == "shared.py" for c in simulation.textual_conflicts)
        assert "shared.py" in simulation.modified_both_sides
        assert simulation.unrelated_histories is False
        assert simulation.fast_forward is False

    def test_unrelated_histories(self, tmp_git_repo, branch_builder) -> None:
        repo, src, tgt, base = _setup_diverged(tmp_git_repo, branch_builder)
        # Force unrelated histories: pass base=None
        simulation = simulate_merge(repo, src, tgt, None)
        assert simulation.unrelated_histories
        assert simulation.conflict_count == 0

    def test_fast_forward(self, tmp_git_repo, branch_builder) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))
        branch_builder.checkout("feature")
        feature_tip = branch_builder.write_and_commit(
            "only_feature.py", "x = 1\n", "feature only"
        )
        simulation = simulate_merge(repo, initial, str(feature_tip), initial)
        assert simulation.fast_forward
        assert not simulation.has_conflicts

    def test_modify_delete_conflict(self, tmp_git_repo, branch_builder) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)

        # Create a file on main, commit, then branch
        main_with_file = branch_builder.write_and_commit(
            "victim.py", "pass\n", "add victim"
        )
        branch_builder.create_branch("feature", at=main_with_file)

        # Modify victim.py on main
        main_tip = branch_builder.write_and_commit(
            "victim.py", "pass  # edited\n", "main edits victim"
        )
        # Delete on feature
        branch_builder.checkout("feature")
        feature_tip = branch_builder.delete_and_commit("victim.py", "feature deletes victim")

        base = compute_merge_base(repo, str(main_tip), str(feature_tip))
        simulation = simulate_merge(repo, str(main_tip), str(feature_tip), base)
        assert simulation.has_conflicts
        kinds = {c.kind for c in simulation.textual_conflicts if c.path == "victim.py"}
        assert "modify/delete" in kinds

    def test_no_overlap_no_conflicts(self, tmp_git_repo, branch_builder) -> None:
        repo = VcaiasRepo(tmp_git_repo)
        initial = str(tmp_git_repo.head.target)
        branch_builder.create_branch("feature", at=pygit2.Oid(hex=initial))

        main_tip = branch_builder.write_and_commit("only_main.py", "x = 1\n", "main")
        branch_builder.checkout("feature")
        feature_tip = branch_builder.write_and_commit("only_feature.py", "y = 2\n", "feature")

        base = compute_merge_base(repo, str(main_tip), str(feature_tip))
        simulation = simulate_merge(repo, str(main_tip), str(feature_tip), base)
        assert not simulation.has_conflicts
        assert simulation.modified_both_sides == set()
