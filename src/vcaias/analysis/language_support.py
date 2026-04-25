"""Language registry mapping file extensions to language metadata.

Each language has:
- A canonical name (used by the AI prompts and config)
- A list of file extensions
- A tree-sitter grammar package name (for AST parsing)
- Applicable static analysis tools
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Language:
    """Metadata for a supported programming language."""

    name: str
    extensions: list[str] = field(default_factory=list)
    tree_sitter_package: str = ""
    static_tools: list[str] = field(default_factory=list)


# Phase 1 language registry
LANGUAGES: list[Language] = [
    Language(
        name="python",
        extensions=[".py", ".pyi", ".pyw"],
        tree_sitter_package="tree_sitter_python",
        static_tools=["bandit", "tree_sitter"],
    ),
    Language(
        name="javascript",
        extensions=[".js", ".jsx", ".mjs", ".cjs"],
        tree_sitter_package="tree_sitter_javascript",
        static_tools=["tree_sitter"],
    ),
    Language(
        name="typescript",
        extensions=[".ts", ".tsx"],
        tree_sitter_package="tree_sitter_typescript",
        static_tools=["tree_sitter"],
    ),
    Language(
        name="java",
        extensions=[".java"],
        tree_sitter_package="tree_sitter_java",
        static_tools=["tree_sitter"],
    ),
    Language(
        name="go",
        extensions=[".go"],
        tree_sitter_package="tree_sitter_go",
        static_tools=["tree_sitter"],
    ),
    Language(
        name="rust",
        extensions=[".rs"],
        tree_sitter_package="tree_sitter_rust",
        static_tools=["tree_sitter"],
    ),
    Language(
        name="c",
        extensions=[".c", ".h"],
        tree_sitter_package="tree_sitter_c",
        static_tools=["tree_sitter"],
    ),
    Language(
        name="cpp",
        extensions=[".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"],
        tree_sitter_package="tree_sitter_cpp",
        static_tools=["tree_sitter"],
    ),
]


class LanguageRegistry:
    """Lookup registry for languages by extension or name."""

    def __init__(self, languages: list[Language] | None = None) -> None:
        self._languages = languages if languages is not None else LANGUAGES
        self._by_name: dict[str, Language] = {lang.name: lang for lang in self._languages}
        self._by_extension: dict[str, Language] = {}
        for lang in self._languages:
            for ext in lang.extensions:
                self._by_extension[ext.lower()] = lang

    def get_by_name(self, name: str) -> Language | None:
        return self._by_name.get(name.lower())

    def detect_language(self, file_path: str) -> Language | None:
        """Detect the language of a file from its extension."""
        ext = Path(file_path).suffix.lower()
        return self._by_extension.get(ext)

    def register(self, language: Language) -> None:
        """Register a new language (or overwrite an existing entry by name)."""
        self._languages = [l for l in self._languages if l.name != language.name]
        self._languages.append(language)
        self._by_name[language.name] = language
        for ext in language.extensions:
            self._by_extension[ext.lower()] = language

    def all_languages(self) -> list[Language]:
        return list(self._languages)

    def supported_extensions(self) -> list[str]:
        return list(self._by_extension.keys())


# Default singleton for convenience
default_registry = LanguageRegistry()
