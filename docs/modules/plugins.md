# `plugins/` — plugin system

The plugin system lets third parties add languages, AI providers, and lifecycle hooks to VCAIAS without forking the codebase.

| File | Responsibility |
|---|---|
| `interface.py` | The plugin ABCs (`VcaiasPlugin`, `LanguagePlugin`, `AIProviderPlugin`) and context dataclasses. |
| `loader.py` | Entry-point discovery via `importlib.metadata`. |
| `manager.py` | `PluginManager` — registration, hook dispatch, lifecycle. |

For a tutorial on writing a plugin, see [plugin-development.md](../plugin-development.md). This page covers what plugins *are* and how the host loads them.

## How plugins are found

VCAIAS uses Python entry points under the `vcaias.plugins` group. A plugin package declares itself in its own `pyproject.toml`:

```toml
[project.entry-points."vcaias.plugins"]
my-plugin = "my_package:MyPlugin"
```

When the user `pip install`s the package, VCAIAS auto-discovers it on next launch. No registration code needed in user space.

`plugins.enabled: true` in `.vcaias.yml` (the default) enables discovery. Set it to `false` to ignore all plugins.

## The three plugin types

### `VcaiasPlugin` (generic)

Implement lifecycle hooks. Useful for sending findings to your own dashboard, customizing output, etc.

Hooks:

| Hook | Fires when |
|---|---|
| `on_pre_commit(ctx)` | After the pre-commit pipeline runs, before the commit decision. |
| `on_merge_predict(ctx)` | After a merge prediction completes. |
| `on_security_scan(ctx)` | After a security scan completes. |
| `on_doc_generate(ctx)` | After doc generation completes. |

Each hook receives a context object (`PreCommitContext`, `MergeContext`, etc.) with the report and the configuration. Hooks are read-only — they cannot block or modify the result.

Hook exceptions are caught and logged; one misbehaving plugin can't take down the pipeline.

### `LanguagePlugin`

Adds support for a new programming language. The plugin declares:

- File extensions it claims (e.g., `.kt`).
- A tree-sitter grammar (a `Language` object).
- Optional: language-specific static analyzers.

The `LanguageRegistry` picks it up automatically.

### `AIProviderPlugin`

Adds a new LLM provider. The plugin implements the `AIProvider` ABC from `ai/base.py` and is registered into `ProviderRegistry`. Once registered, the provider is selectable in `.vcaias.yml`:

```yaml
ai:
  primary_provider: my-custom-provider
```

## Lifecycle

`PluginManager`:

1. On VCAIAS startup, calls `loader.discover_plugins()` to enumerate entry points.
2. Instantiates each plugin (calling its `__init__(config)` if defined).
3. Calls `setup()` on every plugin.
4. Registers each plugin's hooks.
5. On shutdown, calls `teardown()` on every plugin in reverse order.

If a plugin raises during `setup()`, it's removed from the active list and logged. Other plugins continue to load.

## Listing installed plugins

```bash
vcaias config show | grep plugins
```

…will (in a future release) list discovered plugins and their entry points. For now, you can introspect from Python:

```python
from vcaias.plugins.loader import discover_plugins
for ep, plugin_cls in discover_plugins():
    print(ep.name, plugin_cls)
```

## What plugins cannot do

By design, plugins:

- Cannot modify the `Finding` list before the blocking decision (read-only hooks).
- Cannot disable other plugins.
- Cannot bypass `block_on_critical`.

These limits exist to keep the trust model simple: a plugin can observe and extend, but cannot weaken VCAIAS's guarantees.
