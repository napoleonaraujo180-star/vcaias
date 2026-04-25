"""Tests for the tree-sitter parser wrapper.

These tests are resilient to the tree-sitter grammar packages being
missing: when tree-sitter itself isn't available they just assert that
``ParseResult`` reports the error cleanly, so the parser's graceful-
degradation contract is still exercised.
"""

from __future__ import annotations

import importlib

import pytest

from vcaias.analysis.tree_sitter_parser import FunctionNode, ParseResult, TreeSitterParser


def _has_python_grammar() -> bool:
    try:
        importlib.import_module("tree_sitter_python")
        return True
    except ImportError:
        return False


class TestFunctionNode:
    def test_contains_line(self) -> None:
        fn = FunctionNode(name="foo", start_line=10, end_line=20)
        assert fn.contains_line(10)
        assert fn.contains_line(20)
        assert fn.contains_line(15)
        assert not fn.contains_line(9)
        assert not fn.contains_line(21)

    def test_overlaps_range(self) -> None:
        fn = FunctionNode(name="foo", start_line=10, end_line=20)
        assert fn.overlaps_range(5, 15)
        assert fn.overlaps_range(15, 25)
        assert fn.overlaps_range(12, 18)
        assert not fn.overlaps_range(1, 5)
        assert not fn.overlaps_range(25, 30)


class TestTreeSitterParser:
    def test_parse_unknown_language(self) -> None:
        parser = TreeSitterParser()
        result = parser.parse(b"", "klingon")
        assert not result.is_success
        assert result.error is not None

    @pytest.mark.skipif(
        not _has_python_grammar(),
        reason="tree_sitter_python not installed",
    )
    def test_parse_python_extracts_functions(self) -> None:
        parser = TreeSitterParser()
        source = b'''
def alpha():
    return 1

def beta(x):
    if x:
        return x
    return 0
'''
        result = parser.parse(source, "python")
        assert result.is_success
        names = {fn.name for fn in result.functions}
        assert {"alpha", "beta"} <= names

    @pytest.mark.skipif(
        not _has_python_grammar(),
        reason="tree_sitter_python not installed",
    )
    def test_extract_changed_functions(self) -> None:
        parser = TreeSitterParser()
        source = b'''
def alpha():
    return 1

def beta():
    return 2

def gamma():
    return 3
'''
        result = parser.parse(source, "python")
        assert result.is_success

        # Find function containing "beta"
        beta_fn = next(fn for fn in result.functions if fn.name == "beta")
        ranges = [(beta_fn.start_line, beta_fn.end_line)]
        changed = parser.extract_changed_functions(result, ranges)
        assert any(fn.name == "beta" for fn in changed)

    def test_parse_result_is_success_false_without_tree(self) -> None:
        result = ParseResult(language="python", error="nope")
        assert not result.is_success
