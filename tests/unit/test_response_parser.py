"""Tests for response parsing from LLM output."""

from __future__ import annotations

from vcaias.ai.base import AIResponse, TokenUsage
from vcaias.ai.response_parser import (
    _extract_json,
    parse_doc_generation_response,
    parse_findings_response,
    parse_merge_prediction_response,
)
from vcaias.core.findings import FindingCategory, Severity


def _make_response(content: str, provider: str = "test") -> AIResponse:
    return AIResponse(content=content, model="test", provider=provider)


class TestExtractJson:
    def test_plain_json(self) -> None:
        assert _extract_json('{"a": 1}') == '{"a": 1}'

    def test_json_in_code_block(self) -> None:
        text = '```json\n{"a": 1}\n```'
        assert _extract_json(text) == '{"a": 1}'

    def test_json_with_surrounding_text(self) -> None:
        text = 'Here is the result: {"a": 1} hope that helps!'
        assert _extract_json(text) == '{"a": 1}'


class TestParseFindingsResponse:
    def test_valid_findings(self) -> None:
        content = """{
            "findings": [
                {
                    "category": "BUG",
                    "severity": "HIGH",
                    "title": "Null pointer dereference",
                    "description": "Variable x could be None when .strip() is called on line 5",
                    "file_path": "app.py",
                    "line_start": 5,
                    "line_end": 5,
                    "suggestion": "Add a None check before calling .strip()"
                }
            ]
        }"""
        findings = parse_findings_response(_make_response(content))
        assert len(findings) == 1
        assert findings[0].category == FindingCategory.BUG
        assert findings[0].severity == Severity.HIGH
        assert findings[0].title == "Null pointer dereference"
        assert findings[0].source == "ai:test"

    def test_empty_findings(self) -> None:
        content = '{"findings": []}'
        findings = parse_findings_response(_make_response(content))
        assert findings == []

    def test_multiple_findings(self) -> None:
        content = """{
            "findings": [
                {"category": "BUG", "severity": "HIGH", "title": "Bug 1",
                 "description": "desc1", "file_path": "a.py", "line_start": 1},
                {"category": "SECURITY", "severity": "CRITICAL", "title": "Vuln 1",
                 "description": "desc2", "file_path": "b.py", "line_start": 10}
            ]
        }"""
        findings = parse_findings_response(_make_response(content))
        assert len(findings) == 2
        assert findings[1].category == FindingCategory.SECURITY
        assert findings[1].severity == Severity.CRITICAL

    def test_json_in_markdown_block(self) -> None:
        content = '```json\n{"findings": [{"category": "STYLE", "severity": "LOW", "title": "t", "description": "d", "file_path": "x.py", "line_start": 1}]}\n```'
        findings = parse_findings_response(_make_response(content))
        assert len(findings) == 1

    def test_malformed_json_fallback(self) -> None:
        content = "BUG: possible null pointer\nSECURITY: hardcoded password"
        findings = parse_findings_response(_make_response(content))
        assert len(findings) == 2
        assert findings[0].confidence == 0.5  # fallback lower confidence

    def test_custom_source(self) -> None:
        content = '{"findings": [{"category": "BUG", "severity": "LOW", "title": "t", "description": "d", "file_path": "x.py", "line_start": 1}]}'
        findings = parse_findings_response(_make_response(content), default_source="static:bandit")
        assert findings[0].source == "static:bandit"

    def test_invalid_json_returns_empty(self) -> None:
        content = "This is not JSON at all and has no patterns either."
        findings = parse_findings_response(_make_response(content))
        assert findings == []

    def test_skips_malformed_items(self) -> None:
        content = '{"findings": [{"category": "BUG"}, {"category": "BUG", "severity": "HIGH", "title": "valid", "description": "d", "file_path": "x.py", "line_start": 1}]}'
        findings = parse_findings_response(_make_response(content))
        # First item is malformed but should still produce a finding with defaults
        assert len(findings) == 2


class TestParseMergePrediction:
    def test_valid_prediction(self) -> None:
        content = '{"semantic_risks": [], "overall_risk": "LOW", "summary": "No conflicts"}'
        result = parse_merge_prediction_response(_make_response(content))
        assert result["overall_risk"] == "LOW"

    def test_invalid_json_returns_default(self) -> None:
        content = "Not valid JSON"
        result = parse_merge_prediction_response(_make_response(content))
        assert result["overall_risk"] == "LOW"
        assert result["semantic_risks"] == []


class TestParseDocGeneration:
    def test_valid_doc_response(self) -> None:
        content = '{"title": "README", "content": "# Hello", "sections": [], "questions": []}'
        result = parse_doc_generation_response(_make_response(content))
        assert result["title"] == "README"

    def test_invalid_json_returns_raw_content(self) -> None:
        content = "Some raw documentation text"
        result = parse_doc_generation_response(_make_response(content))
        assert result["content"] == content
