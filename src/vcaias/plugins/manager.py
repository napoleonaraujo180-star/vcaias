"""Plugin lifecycle manager and hook dispatcher.

The :class:`PluginManager` is the single entry point for the plugin system.
It handles registration, language/AI-provider wiring, hook dispatch, and
graceful teardown. All hook dispatches swallow plugin exceptions so that a
misbehaving plugin can never crash a VCAIAS operation.

Usage::

    manager = PluginManager()
    manager.load_discovered()           # auto-discover installed plugins
    manager.apply_language_plugins()    # wire new languages into the registry
    # ...commit pipeline runs...
    manager.dispatch_pre_commit(ctx)    # fire hooks
    manager.teardown_all()              # on exit
"""

from __future__ import annotations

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
from vcaias.utils.logging import get_logger

logger = get_logger("plugins.manager")


class PluginManager:
    """Manages plugin instances: registration, dispatch, and teardown."""

    def __init__(self) -> None:
        self._plugins: list[VcaiasPlugin] = []

    # --- Registration --------------------------------------------------------

    @property
    def plugins(self) -> list[VcaiasPlugin]:
        """Return a snapshot of all registered plugins."""
        return list(self._plugins)

    @property
    def plugin_count(self) -> int:
        return len(self._plugins)

    def register(self, plugin: VcaiasPlugin) -> bool:
        """Register and setup a plugin. Returns False if setup fails."""
        try:
            plugin.setup()
            self._plugins.append(plugin)
            logger.debug(
                "Registered plugin '%s' v%s", plugin.name, plugin.version
            )
            return True
        except Exception as exc:
            logger.warning(
                "Plugin '%s' setup() raised and was not registered: %s",
                plugin.name,
                exc,
            )
            return False

    def load_discovered(self) -> int:
        """Discover and register all installed plugins.

        Returns the number of plugins successfully registered.
        """
        loaded = 0
        for cls in discover_plugins():
            try:
                instance = cls()
            except Exception as exc:
                logger.warning(
                    "Could not instantiate plugin class '%s': %s", cls.__qualname__, exc
                )
                continue
            if self.register(instance):
                loaded += 1
        if loaded:
            logger.info("Loaded %d plugin(s)", loaded)
        return loaded

    # --- Wiring into VCAIAS systems ------------------------------------------

    def apply_language_plugins(self) -> None:
        """Register languages from LanguagePlugin instances into the default registry."""
        from vcaias.analysis.language_support import Language, default_registry

        for plugin in self._plugins:
            if not isinstance(plugin, LanguagePlugin):
                continue
            lang = Language(
                name=plugin.language_name,
                extensions=plugin.extensions,
                tree_sitter_package=plugin.tree_sitter_package or "",
                static_tools=plugin.static_tools,
            )
            try:
                default_registry.register(lang)
                logger.debug(
                    "Language plugin '%s' registered language '%s' with extensions %s",
                    plugin.name,
                    plugin.language_name,
                    plugin.extensions,
                )
            except Exception as exc:
                logger.warning(
                    "Language plugin '%s' failed to register language: %s",
                    plugin.name,
                    exc,
                )

    def apply_ai_provider_plugins(self, registry) -> None:
        """Create and register AI providers from AIProviderPlugin instances.

        Args:
            registry: A :class:`~vcaias.ai.registry.ProviderRegistry` instance.
        """
        for plugin in self._plugins:
            if not isinstance(plugin, AIProviderPlugin):
                continue
            try:
                provider = plugin.create_provider()
                registry.register(provider)
                logger.debug(
                    "AI provider plugin '%s' registered provider '%s'",
                    plugin.name,
                    provider.name,
                )
            except Exception as exc:
                logger.warning(
                    "AI provider plugin '%s' failed to create provider: %s",
                    plugin.name,
                    exc,
                )

    # --- Hook dispatch -------------------------------------------------------

    def dispatch_pre_commit(self, ctx: PreCommitContext) -> None:
        """Dispatch the on_pre_commit hook to all registered plugins."""
        self._dispatch("on_pre_commit", ctx)

    def dispatch_merge_predict(self, ctx: MergePredictContext) -> None:
        """Dispatch the on_merge_predict hook to all registered plugins."""
        self._dispatch("on_merge_predict", ctx)

    def dispatch_security_scan(self, ctx: SecurityScanContext) -> None:
        """Dispatch the on_security_scan hook to all registered plugins."""
        self._dispatch("on_security_scan", ctx)

    def dispatch_doc_generate(self, ctx: DocGenerateContext) -> None:
        """Dispatch the on_doc_generate hook to all registered plugins."""
        self._dispatch("on_doc_generate", ctx)

    # --- Lifecycle -----------------------------------------------------------

    def teardown_all(self) -> None:
        """Call teardown() on all registered plugins. Errors are swallowed."""
        for plugin in list(self._plugins):
            try:
                plugin.teardown()
            except Exception as exc:
                logger.warning(
                    "Plugin '%s' teardown() raised: %s", plugin.name, exc
                )
        self._plugins.clear()

    # --- Internal ------------------------------------------------------------

    def _dispatch(self, hook: str, ctx: object) -> None:
        for plugin in self._plugins:
            handler = getattr(plugin, hook, None)
            if handler is None or not callable(handler):
                continue
            try:
                handler(ctx)
            except Exception as exc:
                logger.warning(
                    "Plugin '%s' hook '%s' raised: %s", plugin.name, hook, exc
                )
