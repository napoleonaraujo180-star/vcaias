"""Plugin interface ABCs and hook context dataclasses.

Third-party packages can extend VCAIAS by implementing one of:

- :class:`VcaiasPlugin` – generic plugin with lifecycle hooks
- :class:`LanguagePlugin` – adds a new programming language
- :class:`AIProviderPlugin` – adds a new LLM provider

Plugins are discovered at runtime via the ``vcaias.plugins`` entry-point
group declared in the plugin package's ``pyproject.toml``:

    [project.entry-points."vcaias.plugins"]
    my-plugin = "my_package:MyPlugin"
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Hook context dataclasses
# ---------------------------------------------------------------------------


@dataclass
class PreCommitContext:
    """Context passed to the on_pre_commit hook."""

    repo_path: str
    staged_paths: list[str]
    findings: list[Any] = field(default_factory=list)


@dataclass
class MergePredictContext:
    """Context passed to the on_merge_predict hook."""

    repo_path: str
    source_branch: str
    target_branch: str
    risk_level: str = "LOW"
    summary: str = ""


@dataclass
class SecurityScanContext:
    """Context passed to the on_security_scan hook."""

    repo_path: str
    findings: list[Any] = field(default_factory=list)
    scan_scope: str = "full"


@dataclass
class DocGenerateContext:
    """Context passed to the on_doc_generate hook."""

    repo_path: str
    trigger: str
    target_path: str
    content: str = ""


# ---------------------------------------------------------------------------
# Base plugin ABC
# ---------------------------------------------------------------------------


class VcaiasPlugin(abc.ABC):
    """Base class for all VCAIAS plugins.

    Subclass this and declare hooks you want to respond to. Unimplemented
    hooks are silently skipped by the plugin manager.
    """

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Unique identifier for this plugin (e.g., 'myorg:security-extras')."""

    @property
    def version(self) -> str:
        """Plugin version string. Override to advertise a version."""
        return "0.0.0"

    @property
    def description(self) -> str:
        """Human-readable description shown in diagnostics."""
        return ""

    def setup(self) -> None:
        """Called once when the plugin is first registered.

        Override to initialize connections, load config, etc.
        Raising here will prevent the plugin from being registered.
        """

    def teardown(self) -> None:
        """Called when VCAIAS exits normally.

        Override to close connections or flush buffers.
        Errors are logged but do not propagate.
        """

    def on_pre_commit(self, ctx: PreCommitContext) -> None:
        """Hook fired after the pre-commit analysis pipeline completes."""

    def on_merge_predict(self, ctx: MergePredictContext) -> None:
        """Hook fired after merge conflict prediction completes."""

    def on_security_scan(self, ctx: SecurityScanContext) -> None:
        """Hook fired after security scanning completes."""

    def on_doc_generate(self, ctx: DocGenerateContext) -> None:
        """Hook fired after documentation has been generated and written to disk."""


# ---------------------------------------------------------------------------
# Specialised plugin ABCs
# ---------------------------------------------------------------------------


class LanguagePlugin(VcaiasPlugin, abc.ABC):
    """Plugin that registers a new programming language.

    After registration the language becomes available for tree-sitter
    parsing, AI analysis prompts, and the ``languages`` config filter.

    Example::

        class KotlinPlugin(LanguagePlugin):
            @property
            def language_name(self) -> str:
                return "kotlin"

            @property
            def extensions(self) -> list[str]:
                return [".kt", ".kts"]

            @property
            def tree_sitter_package(self) -> str | None:
                return "tree_sitter_kotlin"
    """

    @property
    @abc.abstractmethod
    def language_name(self) -> str:
        """Canonical language name used in config and prompts (e.g., 'kotlin')."""

    @property
    @abc.abstractmethod
    def extensions(self) -> list[str]:
        """File extensions handled by this language (e.g., ['.kt', '.kts'])."""

    @property
    def tree_sitter_package(self) -> str | None:
        """Optional tree-sitter grammar package name (e.g., 'tree_sitter_kotlin')."""
        return None

    @property
    def static_tools(self) -> list[str]:
        """Static analysis tools applicable to this language."""
        return ["tree_sitter"] if self.tree_sitter_package else []

    @property
    def name(self) -> str:
        return f"language:{self.language_name}"


class AIProviderPlugin(VcaiasPlugin, abc.ABC):
    """Plugin that adds a new LLM provider.

    After registration the provider is available as a fallback in the
    provider chain. Set ``primary_provider`` in ``.vcaias.yml`` to use it
    as the primary provider.

    Example::

        class MistralPlugin(AIProviderPlugin):
            @property
            def provider_id(self) -> str:
                return "mistral"

            def create_provider(self) -> AIProvider:
                from my_mistral import MistralProvider
                return MistralProvider()
    """

    @abc.abstractmethod
    def create_provider(self) -> Any:
        """Create and return an :class:`~vcaias.ai.base.AIProvider` instance."""

    @property
    def provider_id(self) -> str:
        """Unique identifier used in ``.vcaias.yml`` (e.g., 'mistral')."""
        return self.name.removeprefix("provider:")

    @property
    def name(self) -> str:
        return f"provider:{self.provider_id}"
