"""VCAIAS plugin system public API."""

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

__all__ = [
    "VcaiasPlugin",
    "LanguagePlugin",
    "AIProviderPlugin",
    "PreCommitContext",
    "MergePredictContext",
    "SecurityScanContext",
    "DocGenerateContext",
    "PluginManager",
    "discover_plugins",
]
