# Configuration

VCAIAS reads configuration from up to three locations and merges them. Higher-priority values override lower ones.

| Priority | Location | Notes |
|---|---|---|
| 1 (highest) | `./.vcaias.yml` | Project config. Walks up the filesystem looking for it; the closest one wins. |
| 2 | `~/.config/vcaias/config.yml` (Unix) or `%APPDATA%\vcaias\config.yml` (Windows) | User config. |
| 3 (lowest) | Built-in defaults | Defined in `src/vcaias/config/defaults.py`. |

Merging is **deep** — nested dicts are merged key-by-key, lists are replaced wholesale.

The fastest way to get a working `.vcaias.yml` is to copy the example:

```bash
cp .vcaias.yml.example .vcaias.yml
```

This page documents every option.

---

## Top-level structure

```yaml
vcaias:
  version: 1

ai:        { ... }
analysis:  { ... }
security:  { ... }
merge:     { ... }
docs:      { ... }
plugins:   { ... }
```

The `vcaias.version` key is reserved for forward-compatible config migrations. Always set it to `1` for now.

---

## `ai`

Controls LLM provider selection and fallback.

```yaml
ai:
  enabled: true
  primary_provider: anthropic
  fallback_order: [openai, ollama]
  timeout_seconds: 8
  providers:
    anthropic:
      model: claude-sonnet-4-20250514
      api_key_env: ANTHROPIC_API_KEY
    openai:
      model: gpt-4o
      api_key_env: OPENAI_API_KEY
    ollama:
      model: codellama:13b
      host: http://localhost:11434
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Master switch. If `false`, all AI passes are skipped — only static analysis runs. |
| `primary_provider` | `anthropic` | First provider tried for every AI call. Must be a key under `providers`. |
| `fallback_order` | `[openai, ollama]` | Providers tried in order if the primary fails or times out. |
| `timeout_seconds` | `8` | Per-provider timeout. Doc generation uses 2.5× this. |
| `providers.<name>.model` | (per provider) | Model identifier passed to the SDK. |
| `providers.<name>.api_key_env` | (per provider) | Environment variable name to read the API key from. |
| `providers.ollama.host` | `http://localhost:11434` | URL of your Ollama server. |

If all configured providers fail, VCAIAS logs a warning and proceeds with static analysis only — pre-commit will not block on AI failures alone.

---

## `analysis`

Controls the pre-commit analysis pipeline and the cache.

```yaml
analysis:
  pre_commit:
    enabled: true
    severity_threshold: medium
    max_findings_before_block: 3
    languages: [python, javascript, typescript, java, go, rust, c, cpp]
    context_lines: 20
  cache:
    enabled: true
    ttl_hours: 24
```

| Key | Default | Description |
|---|---|---|
| `pre_commit.enabled` | `true` | Master switch for the pre-commit pipeline. |
| `pre_commit.severity_threshold` | `medium` | Findings below this level are not shown. Order: `info < low < medium < high < critical`. |
| `pre_commit.max_findings_before_block` | `3` | If more than this many `HIGH` findings appear, the commit is blocked. |
| `pre_commit.languages` | `[python, javascript, typescript, java, go, rust, c, cpp]` | Which languages to analyze. Files outside this set are skipped (still committed). |
| `pre_commit.context_lines` | `20` | Lines of context included around each diff hunk in the AI prompt. |
| `cache.enabled` | `true` | Whether to cache analysis results in `.vcaias/cache.db`. |
| `cache.ttl_hours` | `24` | How long cache entries live before being invalidated. |

`CRITICAL` findings always block, regardless of `severity_threshold` and `max_findings_before_block`. `vcaias commit --force` overrides.

---

## `security`

Controls the security scanner (used both by `vcaias scan` and inside `vcaias commit`).

```yaml
security:
  enabled: true
  block_on_critical: true
  ai_augmentation: true
  cve_check: true
  license_check: true
  allowed_licenses: [MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC]
  custom_rules: []
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Master switch. |
| `block_on_critical` | `true` | Whether `CRITICAL` security findings block commits. |
| `ai_augmentation` | `true` | Whether the LLM filters false positives and suggests fixes for findings. |
| `cve_check` | `true` | Whether to query OSV.dev for dependency vulnerabilities. |
| `license_check` | `true` | Whether to validate dependency licenses. |
| `allowed_licenses` | `[MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC]` | Allowlist for license check. Anything else triggers a finding. |
| `custom_rules` | `[]` | List of custom regex/tree-sitter rules. See below. |

### Custom rules

Each entry in `custom_rules` defines a pattern matched against staged file contents:

```yaml
security:
  custom_rules:
    - id: HARDCODED_INTERNAL_TOKEN
      severity: high
      pattern: "INTERNAL_TOKEN_[A-Z0-9]{16}"
      message: "Looks like an internal token committed in source."
      languages: [python, javascript, typescript]
```

| Field | Required | Description |
|---|---|---|
| `id` | yes | Unique short identifier shown in findings. |
| `severity` | yes | `info`, `low`, `medium`, `high`, `critical`. |
| `pattern` | yes | Python `re` regex applied to file contents. |
| `message` | yes | Human-readable explanation shown in the report. |
| `languages` | no | Restrict to specific languages. Omit for all. |

---

## `merge`

Controls the merge predictor.

```yaml
merge:
  predict_before_merge: true
  semantic_analysis: true
  divergence_alert_days: 7
```

| Key | Default | Description |
|---|---|---|
| `predict_before_merge` | `true` | Whether plain `vcaias merge <branch>` runs prediction before executing. |
| `semantic_analysis` | `true` | Whether to send dual diffs to the LLM for semantic conflict detection (the slower, more thorough layer). |
| `divergence_alert_days` | `7` | If your branch diverged more than this many days ago, surface a warning. |

---

## `docs`

Controls the AI documentation generator.

```yaml
docs:
  enabled: true
  auto_generate_on_commit: true
  auto_commit_docs: false
  ask_context_questions: true
  max_questions: 3
  output_format: markdown
  templates:
    readme: .vcaias/templates/readme.md
    feature: .vcaias/templates/feature.md
  sections:
    - overview
    - installation
    - usage
    - api_reference
    - configuration
    - examples
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Master switch. |
| `auto_generate_on_commit` | `true` | Trigger doc generation after a successful `vcaias commit`. Always asks before writing. |
| `auto_commit_docs` | `false` | If `true`, generated docs are auto-committed as `docs: ...`. If `false`, you commit them yourself. |
| `ask_context_questions` | `true` | Allow the LLM to ask up to `max_questions` clarifying questions. |
| `max_questions` | `3` | Cap on interactive questions per run, to avoid friction. |
| `output_format` | `markdown` | `markdown` or `rst`. |
| `templates.readme` | unset | Optional custom README template path. |
| `templates.feature` | unset | Optional custom feature-doc template path. |
| `sections` | (see example) | Which sections to generate, in order. |

---

## `plugins`

Controls plugin discovery.

```yaml
plugins:
  enabled: true
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Whether to load installed plugins (entry points under the `vcaias.plugins` group). |

For details on how plugins are discovered and how to write one, see [plugin-development.md](plugin-development.md) and [modules/plugins.md](modules/plugins.md).

---

## Inspecting the merged config

To see the fully resolved configuration that VCAIAS is actually using:

```bash
vcaias config show
```

To inspect a single key:

```bash
vcaias config get ai.primary_provider
```

To set one (writes to project `.vcaias.yml`):

```bash
vcaias config set analysis.pre_commit.severity_threshold high
```
