# `config/` — configuration loader and schema

The configuration module turns YAML files into typed Pydantic objects that the rest of VCAIAS imports.

| File | Responsibility |
|---|---|
| `loader.py` | The 3-tier loader. Reads project, user, and default configs and merges them. |
| `schema.py` | Pydantic v2 models for every config section. |
| `defaults.py` | The built-in defaults. |

For the *content* of configuration — every key, every default, every option — see [configuration.md](../configuration.md). This page explains how the loader resolves a config and how to access it from code.

## Loading a config

```python
from vcaias.config.loader import load_config

cfg = load_config()                      # discover from cwd
cfg = load_config(project_root="/path")  # explicit project root
```

`load_config()` does:

1. Loads `defaults.py`.
2. Looks for a user config:
   - Unix: `$XDG_CONFIG_HOME/vcaias/config.yml` or `~/.config/vcaias/config.yml`
   - Windows: `%APPDATA%\vcaias\config.yml`
3. Walks up from `project_root` (or cwd) looking for `.vcaias.yml`. The first one found wins.
4. Deep-merges them in order: defaults < user < project.
5. Validates the result against `VcaiasConfig` (Pydantic).
6. Returns the validated `VcaiasConfig` object.

If validation fails, raises `ConfigError` with the field path and reason.

## The schema

Every config section is its own Pydantic model. The top-level model is `VcaiasConfig`:

```python
class VcaiasConfig(BaseModel):
    version: int
    ai: AIConfig
    analysis: AnalysisConfig
    security: SecurityConfig
    merge: MergeConfig
    docs: DocsConfig
    plugins: PluginsConfig
```

Each section model documents its own fields with descriptions and validators. To inspect:

```python
from vcaias.config.schema import VcaiasConfig
print(VcaiasConfig.model_json_schema())
```

Or from the shell:

```bash
vcaias config show
```

## Accessing config from your own code

If you're writing a plugin, you'll get a config-aware context object. Otherwise:

```python
from vcaias.config.loader import load_config

cfg = load_config()
provider = cfg.ai.primary_provider     # str
threshold = cfg.analysis.pre_commit.severity_threshold   # Severity enum
allowed = cfg.security.allowed_licenses    # list[str]
```

All access is type-checked because the schema is Pydantic.

## Merging behavior

The merge is **deep for dicts** and **wholesale-replace for lists**.

For example, if your defaults have:

```yaml
analysis:
  pre_commit:
    languages: [python, javascript]
    severity_threshold: medium
```

…and your project config has:

```yaml
analysis:
  pre_commit:
    languages: [python, go]
```

…the merged result is:

```yaml
analysis:
  pre_commit:
    languages: [python, go]          # replaced wholesale
    severity_threshold: medium       # inherited from defaults
```

This means `languages` (and any other list) is fully overridden when set at a higher tier. To extend a list, repeat the existing values plus your additions.

## Editing config from the CLI

```bash
vcaias config show
vcaias config get ai.primary_provider
vcaias config set ai.primary_provider openai
```

`set` writes to the project-level `.vcaias.yml` (creating it if it doesn't exist). It does not touch the user-level config — that one you edit by hand.
