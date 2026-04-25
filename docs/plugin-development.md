# Plugin development guide

This guide walks you through writing your first VCAIAS plugin from scratch. By the end you'll have a working plugin installed locally and triggered by VCAIAS.

For background on the plugin architecture, see [modules/plugins.md](modules/plugins.md).

## What you can build

| Plugin type | Use it to add… | ABC |
|---|---|---|
| Lifecycle plugin | Custom hooks (e.g., post results to Slack, log to a SIEM) | `VcaiasPlugin` |
| Language plugin | Support for a new programming language | `LanguagePlugin` |
| AI provider plugin | A new LLM backend (e.g., Azure OpenAI, Bedrock, a self-hosted model) | `AIProviderPlugin` |

## 1. Set up the plugin package

A plugin is a normal Python package with a `pyproject.toml` that declares an entry point under the `vcaias.plugins` group:

```
my-vcaias-plugin/
├── pyproject.toml
├── src/
│   └── my_vcaias_plugin/
│       ├── __init__.py
│       └── plugin.py
└── tests/
```

`pyproject.toml`:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "my-vcaias-plugin"
version = "0.1.0"
description = "An example VCAIAS plugin"
requires-python = ">=3.11"
dependencies = ["vcaias>=0.1.0"]

[project.entry-points."vcaias.plugins"]
my-plugin = "my_vcaias_plugin.plugin:MyPlugin"

[tool.hatch.build.targets.wheel]
packages = ["src/my_vcaias_plugin"]
```

The string `"my_vcaias_plugin.plugin:MyPlugin"` tells VCAIAS where to find the class.

## 2. Implement a lifecycle plugin

The simplest plugin reacts to hooks. Here's one that posts pre-commit findings to a webhook:

```python
# src/my_vcaias_plugin/plugin.py
import httpx
from vcaias.plugins.interface import VcaiasPlugin, PreCommitContext

class MyPlugin(VcaiasPlugin):
    name = "webhook-notifier"

    def __init__(self, config: dict | None = None) -> None:
        self.url = (config or {}).get("webhook_url")

    def setup(self) -> None:
        # Called once at startup. Open connections, validate config, etc.
        if not self.url:
            raise ValueError("webhook_url is required")

    def on_pre_commit(self, ctx: PreCommitContext) -> None:
        # ctx.report is the AnalysisReport.
        # ctx.config is the resolved VcaiasConfig.
        if ctx.report.findings:
            httpx.post(self.url, json={
                "files": ctx.report.files_analyzed,
                "findings": [f.model_dump() for f in ctx.report.findings],
            }, timeout=2.0)

    def teardown(self) -> None:
        # Called once at shutdown. Close connections, flush buffers.
        pass
```

Hook handlers are read-only — they cannot block the commit or mutate the report. Exceptions are caught and logged; one bad plugin won't take down the pipeline.

Available hooks:

| Method | Context type | Fires when |
|---|---|---|
| `on_pre_commit(ctx)` | `PreCommitContext` | After pre-commit analysis. |
| `on_merge_predict(ctx)` | `MergePredictContext` | After a merge prediction. |
| `on_security_scan(ctx)` | `SecurityScanContext` | After a security scan. |
| `on_doc_generate(ctx)` | `DocGenerateContext` | After doc generation. |

You only need to implement the hooks you care about.

## 3. Implement a language plugin

To add a language (say, Kotlin):

```python
from vcaias.plugins.interface import LanguagePlugin
from tree_sitter_languages import get_language

class KotlinPlugin(LanguagePlugin):
    name = "kotlin"
    extensions = [".kt", ".kts"]

    def get_grammar(self):
        return get_language("kotlin")
```

When VCAIAS sees a `.kt` file in a diff, it will use your grammar for tree-sitter parsing. Bandit/Semgrep run only on languages they natively support, so adding a language doesn't automatically add static security analysis — you'd write that as a separate hook plugin.

## 4. Implement an AI provider plugin

To add a new LLM backend (e.g., Bedrock):

```python
from vcaias.plugins.interface import AIProviderPlugin
from vcaias.ai.base import AIProvider, AIMessage, AIResponse

class BedrockProvider(AIProvider):
    name = "bedrock"

    def __init__(self, config: dict) -> None:
        self.model = config["model"]
        # init bedrock client...

    async def complete(
        self,
        messages: list[AIMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        response_format: str = "text",
        timeout: float = 8.0,
    ) -> AIResponse:
        # Translate messages to your provider's format,
        # call the API, and return AIResponse.
        ...

class BedrockPlugin(AIProviderPlugin):
    name = "bedrock"
    provider_class = BedrockProvider
```

Once installed, users can select your provider in `.vcaias.yml`:

```yaml
ai:
  primary_provider: bedrock
  providers:
    bedrock:
      model: anthropic.claude-3-sonnet
```

## 5. Install and test locally

From the plugin's directory:

```bash
pip install -e .
```

Verify it was discovered:

```python
from vcaias.plugins.loader import discover_plugins
for ep, cls in discover_plugins():
    print(ep.name, cls)
```

You should see your plugin in the output. Run a `vcaias commit` in any repo and your hooks will fire.

## 6. Distribute it

Publish to PyPI:

```bash
python -m build
python -m twine upload dist/*
```

Users install with:

```bash
pip install my-vcaias-plugin
```

…and the next time they run `vcaias`, your plugin loads automatically. No config changes required (unless your plugin needs configuration, in which case document the relevant `.vcaias.yml` keys in your README).

## Best practices

- **Be defensive in hooks.** Exceptions are caught, but they still pollute the log. Catch your own errors.
- **Be fast.** Hooks run inline. Don't make synchronous network calls without a tight timeout.
- **Don't write to the repo from a hook** unless that's your explicit purpose (like the docs generator). Surprising side-effects erode trust.
- **Version-pin VCAIAS** in your dependencies (`vcaias>=0.1.0,<0.2.0`) so you don't break on upgrades.
- **Test against a mocked provider.** VCAIAS exposes test fixtures in `tests/conftest.py`; copy the patterns there.
