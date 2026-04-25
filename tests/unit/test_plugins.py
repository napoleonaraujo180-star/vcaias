"""Unit tests for the plugin system.

Covers:
- VcaiasPlugin, LanguagePlugin, AIProviderPlugin ABCs
- PluginManager registration, lifecycle, and hook dispatch
- Error isolation (setup/hook/teardown failures are swallowed)
- LanguagePlugin wiring into the LanguageRegistry
- AIProviderPlugin wiring into a ProviderRegistry
- discover_plugins() with mocked entry points
"""

from __future__ import annotations

import importlib.metadata
from unittest.mock import MagicMock, patch

import pytest

from vcaias.plugins.interface import (
    AIProviderPlugin,
    DocGenerateContext,
    LanguagePlugin,
    MergePredictContext,
    PreCommitContext,
    SecurityScanContext,
    VcaiasPlugin,
)
from vcaias.plugins.loader import discover_plugins
from vcaias.plugins.manager import PluginManager


# ---------------------------------------------------------------------------
# Concrete test-double implementations
# ---------------------------------------------------------------------------


class NoOpPlugin(VcaiasPlugin):
    @property
    def name(self) -> str:
        return "test:noop"

    @property
    def version(self) -> str:
        return "1.0.0"


class RecordingPlugin(VcaiasPlugin):
    """Records every hook call for assertion."""

    def __init__(self) -> None:
        self.setup_called = False
        self.teardown_called = False
        self.pre_commit_ctx: PreCommitContext | None = None
        self.merge_ctx: MergePredictContext | None = None
        self.security_ctx: SecurityScanContext | None = None
        self.doc_ctx: DocGenerateContext | None = None

    @property
    def name(self) -> str:
        return "test:recording"

    def setup(self) -> None:
        self.setup_called = True

    def teardown(self) -> None:
        self.teardown_called = True

    def on_pre_commit(self, ctx: PreCommitContext) -> None:
        self.pre_commit_ctx = ctx

    def on_merge_predict(self, ctx: MergePredictContext) -> None:
        self.merge_ctx = ctx

    def on_security_scan(self, ctx: SecurityScanContext) -> None:
        self.security_ctx = ctx

    def on_doc_generate(self, ctx: DocGenerateContext) -> None:
        self.doc_ctx = ctx


class BrokenSetupPlugin(VcaiasPlugin):
    @property
    def name(self) -> str:
        return "test:broken-setup"

    def setup(self) -> None:
        raise RuntimeError("Setup intentionally failed")


class BrokenHookPlugin(VcaiasPlugin):
    @property
    def name(self) -> str:
        return "test:broken-hook"

    def on_pre_commit(self, ctx: PreCommitContext) -> None:
        raise ValueError("Hook intentionally failed")


class BrokenTeardownPlugin(VcaiasPlugin):
    @property
    def name(self) -> str:
        return "test:broken-teardown"

    def teardown(self) -> None:
        raise RuntimeError("Teardown intentionally failed")


class KotlinPlugin(LanguagePlugin):
    @property
    def language_name(self) -> str:
        return "kotlin"

    @property
    def extensions(self) -> list[str]:
        return [".kt", ".kts"]

    @property
    def tree_sitter_package(self) -> str | None:
        return None


class FakeAIProvider:
    """Minimal stand-in for vcaias.ai.base.AIProvider."""

    name = "fake-ai"

    async def is_available(self) -> bool:
        return True

    async def complete(self, messages, **kwargs):
        raise NotImplementedError


class FakeAIPlugin(AIProviderPlugin):
    @property
    def provider_id(self) -> str:
        return "fake-ai"

    def create_provider(self):
        return FakeAIProvider()


# ---------------------------------------------------------------------------
# PluginManager — registration
# ---------------------------------------------------------------------------


class TestPluginManagerRegistration:
    def test_register_calls_setup(self) -> None:
        plugin = RecordingPlugin()
        manager = PluginManager()
        manager.register(plugin)
        assert plugin.setup_called

    def test_register_returns_true_on_success(self) -> None:
        manager = PluginManager()
        result = manager.register(NoOpPlugin())
        assert result is True

    def test_register_returns_false_when_setup_raises(self) -> None:
        manager = PluginManager()
        result = manager.register(BrokenSetupPlugin())
        assert result is False
        assert manager.plugin_count == 0

    def test_broken_setup_does_not_add_plugin(self) -> None:
        manager = PluginManager()
        manager.register(BrokenSetupPlugin())
        assert manager.plugin_count == 0

    def test_plugins_property_returns_snapshot(self) -> None:
        manager = PluginManager()
        p = NoOpPlugin()
        manager.register(p)
        snapshot = manager.plugins
        assert p in snapshot
        assert snapshot is not manager._plugins  # it's a copy


# ---------------------------------------------------------------------------
# PluginManager — hook dispatch
# ---------------------------------------------------------------------------


class TestHookDispatch:
    def test_dispatch_pre_commit(self) -> None:
        plugin = RecordingPlugin()
        manager = PluginManager()
        manager.register(plugin)
        ctx = PreCommitContext(repo_path="/tmp/repo", staged_paths=["a.py"])
        manager.dispatch_pre_commit(ctx)
        assert plugin.pre_commit_ctx is ctx

    def test_dispatch_merge_predict(self) -> None:
        plugin = RecordingPlugin()
        manager = PluginManager()
        manager.register(plugin)
        ctx = MergePredictContext(
            repo_path="/tmp/repo",
            source_branch="feature",
            target_branch="main",
            risk_level="HIGH",
            summary="Conflict detected",
        )
        manager.dispatch_merge_predict(ctx)
        assert plugin.merge_ctx is ctx

    def test_dispatch_security_scan(self) -> None:
        plugin = RecordingPlugin()
        manager = PluginManager()
        manager.register(plugin)
        ctx = SecurityScanContext(repo_path="/tmp/repo", findings=[], scan_scope="staged")
        manager.dispatch_security_scan(ctx)
        assert plugin.security_ctx is ctx

    def test_dispatch_doc_generate(self) -> None:
        plugin = RecordingPlugin()
        manager = PluginManager()
        manager.register(plugin)
        ctx = DocGenerateContext(
            repo_path="/tmp/repo",
            trigger="new_project",
            target_path="/tmp/repo/README.md",
            content="# Hello",
        )
        manager.dispatch_doc_generate(ctx)
        assert plugin.doc_ctx is ctx

    def test_broken_hook_does_not_propagate(self) -> None:
        """A plugin that raises in a hook should not crash the dispatch."""
        manager = PluginManager()
        manager.register(BrokenHookPlugin())
        ctx = PreCommitContext(repo_path="/tmp/repo", staged_paths=[])
        manager.dispatch_pre_commit(ctx)  # must not raise

    def test_dispatch_to_multiple_plugins(self) -> None:
        p1 = RecordingPlugin()
        p2 = RecordingPlugin()
        manager = PluginManager()
        manager.register(p1)
        manager.register(p2)
        ctx = PreCommitContext(repo_path="/tmp/repo", staged_paths=["x.py"])
        manager.dispatch_pre_commit(ctx)
        assert p1.pre_commit_ctx is ctx
        assert p2.pre_commit_ctx is ctx

    def test_noop_plugin_hooks_are_skipped_silently(self) -> None:
        """NoOpPlugin has default (no-op) hook implementations — no exception."""
        manager = PluginManager()
        manager.register(NoOpPlugin())
        ctx = PreCommitContext(repo_path="/tmp", staged_paths=[])
        manager.dispatch_pre_commit(ctx)  # must not raise


# ---------------------------------------------------------------------------
# PluginManager — teardown
# ---------------------------------------------------------------------------


class TestTeardown:
    def test_teardown_calls_plugin_teardown(self) -> None:
        plugin = RecordingPlugin()
        manager = PluginManager()
        manager.register(plugin)
        manager.teardown_all()
        assert plugin.teardown_called

    def test_teardown_clears_plugin_list(self) -> None:
        manager = PluginManager()
        manager.register(NoOpPlugin())
        manager.teardown_all()
        assert manager.plugin_count == 0

    def test_broken_teardown_does_not_propagate(self) -> None:
        manager = PluginManager()
        manager.register(BrokenTeardownPlugin())
        manager.teardown_all()  # must not raise


# ---------------------------------------------------------------------------
# LanguagePlugin wiring
# ---------------------------------------------------------------------------


class TestLanguagePlugin:
    def test_name_is_prefixed(self) -> None:
        assert KotlinPlugin().name == "language:kotlin"

    def test_apply_registers_language(self) -> None:
        from vcaias.analysis.language_support import LanguageRegistry

        registry = LanguageRegistry([])  # empty registry
        manager = PluginManager()
        manager.register(KotlinPlugin())

        # Monkeypatch default_registry for this test
        import vcaias.plugins.manager as pm_module
        import vcaias.analysis.language_support as ls_module

        original = ls_module.default_registry
        ls_module.default_registry = registry
        try:
            manager.apply_language_plugins()
        finally:
            ls_module.default_registry = original

        lang = registry.get_by_name("kotlin")
        assert lang is not None
        assert lang.name == "kotlin"
        assert ".kt" in lang.extensions

    def test_language_registry_register_overwrites(self) -> None:
        from vcaias.analysis.language_support import Language, LanguageRegistry

        registry = LanguageRegistry([])
        lang_v1 = Language(name="kotlin", extensions=[".kt"])
        lang_v2 = Language(name="kotlin", extensions=[".kt", ".kts"])
        registry.register(lang_v1)
        registry.register(lang_v2)
        result = registry.get_by_name("kotlin")
        assert result is not None
        assert ".kts" in result.extensions
        # Should only be one entry
        assert sum(1 for l in registry.all_languages() if l.name == "kotlin") == 1

    def test_language_registry_detect_by_extension(self) -> None:
        from vcaias.analysis.language_support import Language, LanguageRegistry

        registry = LanguageRegistry([])
        registry.register(Language(name="kotlin", extensions=[".kt", ".kts"]))
        assert registry.detect_language("Main.kt") is not None
        assert registry.detect_language("build.kts") is not None
        assert registry.detect_language("nope.py") is None


# ---------------------------------------------------------------------------
# AIProviderPlugin wiring
# ---------------------------------------------------------------------------


class TestAIProviderPlugin:
    def test_name_is_prefixed(self) -> None:
        assert FakeAIPlugin().name == "provider:fake-ai"

    def test_apply_registers_provider(self) -> None:
        from vcaias.ai.registry import ProviderRegistry

        registry = ProviderRegistry()
        manager = PluginManager()
        manager.register(FakeAIPlugin())
        manager.apply_ai_provider_plugins(registry)
        assert "fake-ai" in registry.provider_names

    def test_broken_create_provider_does_not_crash(self) -> None:
        class BrokenProviderPlugin(AIProviderPlugin):
            @property
            def provider_id(self) -> str:
                return "broken"

            def create_provider(self):
                raise RuntimeError("Cannot create provider")

        from vcaias.ai.registry import ProviderRegistry

        registry = ProviderRegistry()
        manager = PluginManager()
        manager.register(BrokenProviderPlugin())
        manager.apply_ai_provider_plugins(registry)  # must not raise
        assert "broken" not in registry.provider_names


# ---------------------------------------------------------------------------
# Plugin discovery (mocked entry points)
# ---------------------------------------------------------------------------


class TestDiscoverPlugins:
    def test_returns_empty_list_when_no_entry_points(self) -> None:
        with patch.object(importlib.metadata, "entry_points", return_value=[]):
            result = discover_plugins()
        assert result == []

    def test_discovers_valid_plugin_class(self) -> None:
        ep = MagicMock(spec=importlib.metadata.EntryPoint)
        ep.name = "test-plugin"
        ep.load.return_value = NoOpPlugin

        with patch.object(importlib.metadata, "entry_points", return_value=[ep]):
            result = discover_plugins()

        assert NoOpPlugin in result

    def test_skips_non_plugin_class(self) -> None:
        class NotAPlugin:
            pass

        ep = MagicMock(spec=importlib.metadata.EntryPoint)
        ep.name = "bad-plugin"
        ep.load.return_value = NotAPlugin

        with patch.object(importlib.metadata, "entry_points", return_value=[ep]):
            result = discover_plugins()

        assert result == []

    def test_skips_entry_point_that_fails_to_load(self) -> None:
        ep = MagicMock(spec=importlib.metadata.EntryPoint)
        ep.name = "broken-ep"
        ep.load.side_effect = ImportError("module not found")

        with patch.object(importlib.metadata, "entry_points", return_value=[ep]):
            result = discover_plugins()

        assert result == []

    def test_skips_non_class_entry_point(self) -> None:
        ep = MagicMock(spec=importlib.metadata.EntryPoint)
        ep.name = "function-ep"
        ep.load.return_value = lambda: None  # a function, not a class

        with patch.object(importlib.metadata, "entry_points", return_value=[ep]):
            result = discover_plugins()

        assert result == []

    def test_load_discovered_instantiates_and_registers(self) -> None:
        ep = MagicMock(spec=importlib.metadata.EntryPoint)
        ep.name = "recording-plugin"
        ep.load.return_value = RecordingPlugin

        manager = PluginManager()
        with patch.object(importlib.metadata, "entry_points", return_value=[ep]):
            count = manager.load_discovered()

        assert count == 1
        assert manager.plugin_count == 1


# ---------------------------------------------------------------------------
# Context dataclasses
# ---------------------------------------------------------------------------


class TestContextDataclasses:
    def test_pre_commit_context_defaults(self) -> None:
        ctx = PreCommitContext(repo_path="/repo", staged_paths=[])
        assert ctx.findings == []

    def test_merge_predict_context_defaults(self) -> None:
        ctx = MergePredictContext(repo_path="/repo", source_branch="a", target_branch="b")
        assert ctx.risk_level == "LOW"
        assert ctx.summary == ""

    def test_security_scan_context_defaults(self) -> None:
        ctx = SecurityScanContext(repo_path="/repo")
        assert ctx.scan_scope == "full"
        assert ctx.findings == []

    def test_doc_generate_context_defaults(self) -> None:
        ctx = DocGenerateContext(repo_path="/repo", trigger="manual", target_path="/README.md")
        assert ctx.content == ""


# ---------------------------------------------------------------------------
# PluginError
# ---------------------------------------------------------------------------


class TestPluginError:
    def test_plugin_error_exit_code(self) -> None:
        from vcaias.utils.errors import PluginError

        err = PluginError("something went wrong", plugin_name="test:plugin")
        assert err.exit_code == 6
        assert err.plugin_name == "test:plugin"
        assert "test:plugin" in str(err)
