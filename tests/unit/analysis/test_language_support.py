"""Tests for the language registry."""

from __future__ import annotations

from vcaias.analysis.language_support import LanguageRegistry, default_registry


class TestLanguageRegistry:
    def test_detect_python(self) -> None:
        lang = default_registry.detect_language("src/foo.py")
        assert lang is not None and lang.name == "python"

    def test_detect_typescript(self) -> None:
        lang = default_registry.detect_language("app/page.tsx")
        assert lang is not None and lang.name == "typescript"

    def test_detect_unknown_extension(self) -> None:
        assert default_registry.detect_language("README.weirdext") is None

    def test_case_insensitive_extensions(self) -> None:
        assert default_registry.detect_language("script.PY") is not None

    def test_get_by_name(self) -> None:
        lang = default_registry.get_by_name("python")
        assert lang is not None and ".py" in lang.extensions

    def test_get_by_name_case_insensitive(self) -> None:
        assert default_registry.get_by_name("PYTHON") is not None

    def test_custom_registry(self) -> None:
        registry = LanguageRegistry()
        names = {lang.name for lang in registry.all_languages()}
        assert {"python", "javascript", "typescript", "java", "go", "rust", "c", "cpp"} <= names

    def test_supported_extensions_includes_py(self) -> None:
        assert ".py" in default_registry.supported_extensions()
