"""Tests for the diff analyzer and deduplicate_findings."""

from __future__ import annotations

from vcaias.core.diff_analyzer import DiffAnalyzer, deduplicate_findings
from vcaias.core.findings import Finding, FindingCategory, Severity
from vcaias.git.staging import DiffHunk, StagedFile


def _finding(
    *,
    file_path: str = "a.py",
    category: FindingCategory = FindingCategory.BUG,
    severity: Severity = Severity.MEDIUM,
    line_start: int = 10,
    line_end: int | None = None,
    confidence: float = 0.8,
    source: str = "ai:mock",
    title: str = "t",
    description: str = "d" * 60,
) -> Finding:
    return Finding(
        category=category,
        severity=severity,
        title=title,
        description=description,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
        confidence=confidence,
        source=source,
    )


def _staged(
    path: str,
    *,
    content: bytes,
    status: str = "modified",
    hunks: list[DiffHunk] | None = None,
) -> StagedFile:
    return StagedFile(
        path=path,
        status=status,
        new_content=content,
        size_bytes=len(content),
        hunks=hunks or [],
    )


class TestDiffAnalyzer:
    def test_analyze_detects_python_language(self) -> None:
        analyzer = DiffAnalyzer()
        staged = _staged("module.py", content=b"def foo():\n    return 1\n")
        enriched = analyzer.analyze(staged)
        assert enriched.language == "python"
        assert enriched.path == "module.py"

    def test_analyze_unknown_language(self) -> None:
        analyzer = DiffAnalyzer()
        staged = _staged("doc.weirdext", content=b"arbitrary")
        enriched = analyzer.analyze(staged)
        assert enriched.language == "unknown"
        assert enriched.changed_functions == []

    def test_analyze_deleted_file_skips_parse(self) -> None:
        analyzer = DiffAnalyzer()
        staged = _staged("gone.py", content=b"", status="deleted")
        enriched = analyzer.analyze(staged)
        assert enriched.changed_functions == []

    def test_to_file_context(self) -> None:
        analyzer = DiffAnalyzer()
        staged = _staged("f.py", content=b"x = 1\n")
        staged.diff_text = "diff --git a/f.py b/f.py\n"
        enriched = analyzer.analyze(staged)
        ctx = enriched.to_file_context()
        assert ctx.path == "f.py"
        assert ctx.language == "python"
        assert "diff --git" in ctx.diff


class TestDeduplicateFindings:
    def test_empty(self) -> None:
        assert deduplicate_findings([]) == []

    def test_no_dupes(self) -> None:
        a = _finding(line_start=10)
        b = _finding(line_start=50)
        result = deduplicate_findings([a, b])
        assert len(result) == 2

    def test_overlapping_same_category_dedupes(self) -> None:
        high = _finding(line_start=10, line_end=15, confidence=0.9, source="ai:x")
        low = _finding(line_start=12, line_end=14, confidence=0.5, source="static:y")
        result = deduplicate_findings([high, low])
        assert len(result) == 1
        # Highest confidence wins, sources merged
        assert result[0].confidence == 0.9
        assert "ai:x" in result[0].source and "static:y" in result[0].source

    def test_different_categories_kept(self) -> None:
        bug = _finding(category=FindingCategory.BUG, line_start=10)
        sec = _finding(category=FindingCategory.SECURITY, line_start=10)
        result = deduplicate_findings([bug, sec])
        assert len(result) == 2

    def test_different_files_kept(self) -> None:
        a = _finding(file_path="a.py", line_start=10)
        b = _finding(file_path="b.py", line_start=10)
        result = deduplicate_findings([a, b])
        assert len(result) == 2

    def test_non_overlapping_same_category_kept(self) -> None:
        a = _finding(line_start=1, line_end=5)
        b = _finding(line_start=20, line_end=25)
        result = deduplicate_findings([a, b])
        assert len(result) == 2
