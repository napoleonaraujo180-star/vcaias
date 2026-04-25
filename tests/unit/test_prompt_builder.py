"""Tests for prompt builder templates."""

from __future__ import annotations

from vcaias.ai.base import Role
from vcaias.ai.prompt_builder import (
    DocContext,
    FileContext,
    MergeContext,
    build_doc_generate_prompt,
    build_merge_predict_prompt,
    build_pre_commit_prompt,
    build_security_prompt,
)


class TestPreCommitPrompt:
    def test_basic_structure(self) -> None:
        files = [
            FileContext(
                path="app.py",
                language="python",
                diff="+ x = None\n+ x.strip()",
                changed_functions=["process_data"],
            )
        ]
        messages = build_pre_commit_prompt(files)
        assert len(messages) == 2
        assert messages[0].role == Role.SYSTEM
        assert messages[1].role == Role.USER
        assert "app.py" in messages[1].content
        assert "python" in messages[1].content
        assert "process_data" in messages[1].content

    def test_multiple_files(self) -> None:
        files = [
            FileContext(path="a.py", language="python", diff="+pass"),
            FileContext(path="b.js", language="javascript", diff="+var x"),
        ]
        messages = build_pre_commit_prompt(files)
        assert "a.py" in messages[1].content
        assert "b.js" in messages[1].content

    def test_project_rules_appended(self) -> None:
        files = [FileContext(path="x.py", language="python", diff="+pass")]
        messages = build_pre_commit_prompt(files, project_rules="No global variables")
        assert "No global variables" in messages[0].content

    def test_json_instruction_in_system(self) -> None:
        files = [FileContext(path="x.py", language="python", diff="+pass")]
        messages = build_pre_commit_prompt(files)
        assert "JSON" in messages[0].content


class TestMergePredictPrompt:
    def test_basic_structure(self) -> None:
        context = MergeContext(
            source_branch="feature-x",
            target_branch="main",
            overlapping_files=["shared.py"],
            source_diffs={"shared.py": "+new_func()"},
            target_diffs={"shared.py": "-old_func()"},
            commits_ahead=5,
            commits_behind=10,
        )
        messages = build_merge_predict_prompt(context)
        assert len(messages) == 2
        assert "feature-x" in messages[1].content
        assert "main" in messages[1].content
        assert "shared.py" in messages[1].content

    def test_empty_overlapping_files(self) -> None:
        context = MergeContext(
            source_branch="a", target_branch="b", overlapping_files=[]
        )
        messages = build_merge_predict_prompt(context)
        assert len(messages) == 2


class TestSecurityPrompt:
    def test_basic_structure(self) -> None:
        files = [
            FileContext(
                path="auth.py",
                language="python",
                diff='+password = "hardcoded123"',
            )
        ]
        messages = build_security_prompt(files)
        assert "security" in messages[0].content.lower()
        assert "auth.py" in messages[1].content

    def test_cwe_mentioned_in_system(self) -> None:
        files = [FileContext(path="x.py", language="python", diff="+pass")]
        messages = build_security_prompt(files)
        assert "CWE" in messages[0].content


class TestDocGeneratePrompt:
    def test_new_project(self) -> None:
        context = DocContext(is_new_project=True, project_name="MyApp")
        messages = build_doc_generate_prompt(context)
        assert "MyApp" in messages[1].content
        assert "new project" in messages[1].content.lower()

    def test_new_feature(self) -> None:
        context = DocContext(is_new_feature=True)
        messages = build_doc_generate_prompt(context)
        assert "new feature" in messages[1].content.lower()

    def test_with_existing_readme(self) -> None:
        context = DocContext(existing_readme="# Old Readme\nSome content")
        messages = build_doc_generate_prompt(context)
        assert "Old Readme" in messages[1].content

    def test_with_user_answers(self) -> None:
        context = DocContext(
            user_answers={"What does this project do?": "It manages widgets"}
        )
        messages = build_doc_generate_prompt(context)
        assert "manages widgets" in messages[1].content
