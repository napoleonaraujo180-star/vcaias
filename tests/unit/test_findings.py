"""Tests for findings, severity, and confidence scoring."""

from __future__ import annotations

from vcaias.ai.confidence import apply_confidence_scores, score_finding
from vcaias.core.findings import (
    AnalysisReport,
    Finding,
    FindingCategory,
    Severity,
)
from vcaias.core.severity import BlockDecision, evaluate_blocking


def _make_finding(
    severity: Severity = Severity.MEDIUM,
    category: FindingCategory = FindingCategory.BUG,
    description: str = "A sufficiently detailed description of the issue that is over fifty chars",
    line_start: int = 10,
    suggestion: str | None = "Fix it",
    **kwargs,
) -> Finding:
    return Finding(
        category=category,
        severity=severity,
        title="Test finding",
        description=description,
        file_path="test.py",
        line_start=line_start,
        suggestion=suggestion,
        **kwargs,
    )


class TestSeverity:
    def test_ordering(self) -> None:
        assert Severity.CRITICAL > Severity.HIGH
        assert Severity.HIGH > Severity.MEDIUM
        assert Severity.MEDIUM > Severity.LOW
        assert Severity.LOW > Severity.INFO

    def test_numeric(self) -> None:
        assert Severity.CRITICAL.numeric == 5
        assert Severity.INFO.numeric == 1

    def test_ge(self) -> None:
        assert Severity.HIGH >= Severity.MEDIUM
        assert Severity.MEDIUM >= Severity.MEDIUM


class TestAnalysisReport:
    def test_counts(self) -> None:
        report = AnalysisReport(
            findings=[
                _make_finding(Severity.CRITICAL),
                _make_finding(Severity.CRITICAL),
                _make_finding(Severity.HIGH),
                _make_finding(Severity.LOW),
            ]
        )
        assert report.critical_count == 2
        assert report.high_count == 1
        assert report.has_blocking_findings is True

    def test_no_blocking(self) -> None:
        report = AnalysisReport(findings=[_make_finding(Severity.LOW)])
        assert report.has_blocking_findings is False

    def test_findings_by_severity(self) -> None:
        report = AnalysisReport(
            findings=[
                _make_finding(Severity.HIGH),
                _make_finding(Severity.LOW),
                _make_finding(Severity.HIGH),
            ]
        )
        assert len(report.findings_by_severity(Severity.HIGH)) == 2

    def test_findings_by_file(self) -> None:
        f1 = _make_finding()
        f2 = Finding(
            category=FindingCategory.BUG,
            severity=Severity.LOW,
            title="other",
            description="d",
            file_path="other.py",
            line_start=1,
        )
        report = AnalysisReport(findings=[f1, f2])
        assert len(report.findings_by_file("test.py")) == 1


class TestBlockingEvaluation:
    def test_critical_blocks(self) -> None:
        report = AnalysisReport(findings=[_make_finding(Severity.CRITICAL)])
        decision = evaluate_blocking(report)
        assert decision.blocked is True
        assert len(decision.blocking_findings) == 1

    def test_low_does_not_block(self) -> None:
        report = AnalysisReport(findings=[_make_finding(Severity.LOW)])
        decision = evaluate_blocking(report)
        assert decision.blocked is False

    def test_too_many_high_blocks(self) -> None:
        findings = [_make_finding(Severity.HIGH) for _ in range(5)]
        report = AnalysisReport(findings=findings)
        decision = evaluate_blocking(report, max_high_before_block=3)
        assert decision.blocked is True

    def test_high_under_threshold_warns(self) -> None:
        findings = [_make_finding(Severity.HIGH) for _ in range(2)]
        report = AnalysisReport(findings=findings)
        decision = evaluate_blocking(report, max_high_before_block=3)
        assert decision.blocked is False
        assert len(decision.warning_findings) == 2

    def test_empty_report_does_not_block(self) -> None:
        report = AnalysisReport()
        decision = evaluate_blocking(report)
        assert decision.blocked is False


class TestConfidenceScoring:
    def test_base_score(self) -> None:
        finding = _make_finding(category=FindingCategory.SECURITY)
        score = score_finding(finding)
        assert 0.8 <= score <= 1.0

    def test_corroboration_bonus(self) -> None:
        finding = _make_finding()
        score_without = score_finding(finding, corroborated_by_static=False)
        score_with = score_finding(finding, corroborated_by_static=True)
        assert score_with > score_without

    def test_vague_description_penalty(self) -> None:
        specific = _make_finding(description="A" * 60)
        vague = _make_finding(description="Short")
        assert score_finding(specific) > score_finding(vague)

    def test_score_clamped(self) -> None:
        finding = _make_finding(description="x", line_start=0, suggestion=None)
        score = score_finding(finding)
        assert 0.1 <= score <= 1.0

    def test_apply_confidence_scores(self) -> None:
        findings = [_make_finding(), _make_finding()]
        scored = apply_confidence_scores(findings)
        assert len(scored) == 2
        assert all(f.confidence > 0 for f in scored)

    def test_corroboration_detected(self) -> None:
        ai_finding = _make_finding(
            category=FindingCategory.BUG, line_start=10, line_end=15
        )
        static_finding = _make_finding(
            category=FindingCategory.BUG, line_start=12, line_end=12
        )
        scored = apply_confidence_scores([ai_finding], static_findings=[static_finding])
        # Should have higher confidence due to corroboration
        plain = apply_confidence_scores([ai_finding])
        assert scored[0].confidence >= plain[0].confidence
