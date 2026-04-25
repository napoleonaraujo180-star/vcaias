"""Tree-sitter based AST parser for semantic code analysis.

Extracts function/class boundaries, changed functions, and complexity metrics.
Falls back gracefully when tree-sitter grammars are not installed.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any

from vcaias.analysis.language_support import Language, LanguageRegistry, default_registry
from vcaias.utils.logging import get_logger

logger = get_logger("analysis.tree_sitter")


@dataclass(frozen=True)
class FunctionNode:
    """A parsed function or method from source code."""

    name: str
    start_line: int
    end_line: int
    start_byte: int = 0
    end_byte: int = 0
    node_type: str = "function"

    def contains_line(self, line: int) -> bool:
        return self.start_line <= line <= self.end_line

    def overlaps_range(self, start: int, end: int) -> bool:
        return not (end < self.start_line or start > self.end_line)


@dataclass
class ParseResult:
    """Result of parsing a source file."""

    language: str
    functions: list[FunctionNode] = field(default_factory=list)
    tree: Any = None
    error: str | None = None

    @property
    def is_success(self) -> bool:
        return self.error is None and self.tree is not None


# Node types that represent function-like constructs in each language
_FUNCTION_NODE_TYPES: dict[str, set[str]] = {
    "python": {"function_definition", "async_function_definition"},
    "javascript": {
        "function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
    },
    "typescript": {
        "function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
        "method_signature",
    },
    "java": {"method_declaration", "constructor_declaration"},
    "go": {"function_declaration", "method_declaration"},
    "rust": {"function_item"},
    "c": {"function_definition"},
    "cpp": {"function_definition"},
}


class TreeSitterParser:
    """Parses source files into ASTs for semantic analysis.

    Lazily loads tree-sitter grammars on first use. If a grammar
    is not available, parsing returns a ParseResult with an error
    message but does not raise.
    """

    def __init__(self, registry: LanguageRegistry | None = None) -> None:
        self._registry = registry or default_registry
        self._parsers: dict[str, Any] = {}
        self._tree_sitter = None

    def _get_tree_sitter(self):
        """Lazy-import the tree_sitter module."""
        if self._tree_sitter is None:
            try:
                self._tree_sitter = importlib.import_module("tree_sitter")
            except ImportError:
                logger.debug("tree_sitter not installed")
                return None
        return self._tree_sitter

    def _get_parser(self, language: Language):
        """Get or create a tree-sitter parser for the given language."""
        if language.name in self._parsers:
            return self._parsers[language.name]

        ts = self._get_tree_sitter()
        if ts is None:
            return None

        if not language.tree_sitter_package:
            return None

        try:
            grammar_module = importlib.import_module(language.tree_sitter_package)
        except ImportError:
            logger.debug(
                "Tree-sitter grammar %s not installed (skip ts analysis for %s)",
                language.tree_sitter_package,
                language.name,
            )
            return None

        try:
            # Newer tree-sitter grammar packages expose a `language()` callable
            if hasattr(grammar_module, "language"):
                lang_ptr = grammar_module.language()
                ts_lang = ts.Language(lang_ptr)
            else:
                return None

            parser = ts.Parser(ts_lang)
            self._parsers[language.name] = parser
            return parser
        except Exception as e:
            logger.warning("Failed to initialize tree-sitter for %s: %s", language.name, e)
            return None

    def parse(self, content: bytes, language_name: str) -> ParseResult:
        """Parse source content and return functions + tree."""
        language = self._registry.get_by_name(language_name)
        if language is None:
            return ParseResult(language=language_name, error=f"Unknown language: {language_name}")

        parser = self._get_parser(language)
        if parser is None:
            return ParseResult(
                language=language_name,
                error=f"Tree-sitter not available for {language_name}",
            )

        try:
            tree = parser.parse(content)
            functions = self._extract_functions(tree, language_name)
            return ParseResult(language=language_name, functions=functions, tree=tree)
        except Exception as e:
            logger.warning("Parse error for %s: %s", language_name, e)
            return ParseResult(language=language_name, error=str(e))

    def parse_file(self, path: str, language_name: str | None = None) -> ParseResult:
        """Parse a file from disk."""
        if language_name is None:
            language = self._registry.detect_language(path)
            if language is None:
                return ParseResult(language="unknown", error=f"Cannot detect language for {path}")
            language_name = language.name

        try:
            with open(path, "rb") as f:
                content = f.read()
        except OSError as e:
            return ParseResult(language=language_name, error=f"Cannot read {path}: {e}")

        return self.parse(content, language_name)

    def _extract_functions(self, tree: Any, language_name: str) -> list[FunctionNode]:
        """Walk the AST and extract all function/method nodes."""
        function_types = _FUNCTION_NODE_TYPES.get(language_name, set())
        if not function_types:
            return []

        functions: list[FunctionNode] = []
        cursor = tree.walk()
        self._walk_tree(cursor, function_types, functions, language_name)
        return functions

    def _walk_tree(
        self,
        cursor: Any,
        function_types: set[str],
        out: list[FunctionNode],
        language_name: str,
    ) -> None:
        """Recursive AST walker to collect function nodes."""
        node = cursor.node
        if node.type in function_types:
            name = self._extract_function_name(node, language_name)
            out.append(
                FunctionNode(
                    name=name,
                    start_line=node.start_point[0] + 1,  # tree-sitter is 0-indexed
                    end_line=node.end_point[0] + 1,
                    start_byte=node.start_byte,
                    end_byte=node.end_byte,
                    node_type=node.type,
                )
            )

        if cursor.goto_first_child():
            while True:
                self._walk_tree(cursor, function_types, out, language_name)
                if not cursor.goto_next_sibling():
                    break
            cursor.goto_parent()

    def _extract_function_name(self, node: Any, language_name: str) -> str:
        """Extract the name of a function node (best-effort per language)."""
        try:
            # Most languages have a named 'name' child
            for child in node.children:
                if child.type in ("identifier", "property_identifier", "field_identifier"):
                    return child.text.decode("utf-8", errors="replace")
            # Fallback: look in named children
            for child in node.named_children:
                if "identifier" in child.type:
                    return child.text.decode("utf-8", errors="replace")
        except Exception:
            pass
        return "<anonymous>"

    def extract_changed_functions(
        self,
        result: ParseResult,
        changed_lines: list[tuple[int, int]],
    ) -> list[FunctionNode]:
        """Return functions that overlap any of the given (start, end) line ranges."""
        changed: list[FunctionNode] = []
        for func in result.functions:
            for start, end in changed_lines:
                if func.overlaps_range(start, end):
                    changed.append(func)
                    break
        return changed

    def compute_complexity(self, node: Any) -> int:
        """Compute cyclomatic complexity for a node.

        Counts control flow branches: if, for, while, case, try, catch,
        and boolean operators. Returns 1 for a trivial function.
        """
        if node is None:
            return 1

        complexity = 1
        branch_types = {
            "if_statement",
            "for_statement",
            "while_statement",
            "do_statement",
            "case_statement",
            "switch_statement",
            "catch_clause",
            "ternary_expression",
            "conditional_expression",
            "boolean_operator",
            "binary_expression",
        }

        def walk(n: Any) -> None:
            nonlocal complexity
            if n.type in branch_types:
                complexity += 1
            for child in n.children:
                walk(child)

        try:
            walk(node)
        except Exception:
            pass
        return complexity
