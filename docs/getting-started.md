# Getting started

This page walks you from "nothing installed" to "first AI-analyzed commit" in about five minutes.

## 1. Install

VCAIAS needs **Python 3.11+** and **Git 2.30+**.

The recommended install uses `pipx`, which keeps VCAIAS in its own virtual environment:

```bash
pipx install "vcaias[all]"
```

If you don't have `pipx`, plain `pip` works too:

```bash
pip install "vcaias[all]"
```

The `[all]` extra pulls in every optional dependency — AI provider SDKs and static-analysis tooling. Available extras:

| Extra | Adds |
|---|---|
| (none) | Core CLI, Git passthrough, config loader |
| `[ai]` | `anthropic`, `openai`, `ollama` clients |
| `[analysis]` | `tree-sitter`, `bandit` |
| `[all]` | Everything above |
| `[dev]` | `pytest`, `pytest-cov`, `pytest-asyncio`, `ruff`, `mypy` |

Verify the install:

```bash
vcaias --help
```

You should see the VCAIAS command list. Anything unrecognized is forwarded to `git`, so:

```bash
vcaias status
vcaias log --oneline
```

…both work in any Git repo, immediately.

## 2. Set up an AI provider

VCAIAS supports three providers out of the box, with automatic fallback if one fails. Pick at least one.

### Anthropic Claude (default primary)

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

### OpenAI GPT

```bash
export OPENAI_API_KEY=sk-...
```

### Ollama (fully offline, runs locally)

Install Ollama from [ollama.com](https://ollama.com/), then pull a code model:

```bash
ollama pull codellama:13b
ollama serve   # if it's not already running
```

To make Ollama your primary provider, see the [Configuration](#4-optional-create-vcaiasyml) section below.

> **No AI provider available?** VCAIAS still works. It will run static analysis (tree-sitter, Bandit, Semgrep) and skip AI-only checks, with a clear log message. Pre-commit will still block on critical static findings.

## 3. Run your first analyzed commit

Inside any Git repo:

```bash
# Stage some changes
git add .

# Commit through VCAIAS instead of git
vcaias commit -m "Initial change"
```

You will see something like this:

```
Analyzing 3 staged files...
  ✓ static analysis (tree-sitter, bandit)  [120ms]
  ✓ AI analysis (anthropic/claude-sonnet-4) [3.4s]

Findings: 2 (1 medium, 1 low)
─────────────────────────────────────────────
[MEDIUM] payment.py:42  Possible integer overflow in `calculate_total`
[LOW]    utils.py:11    Unused import `os.path`

Proceed with commit?  [P]roceed / [E]dit/amend / [A]bort:
```

- Press **`p`** to commit.
- Press **`e`** to abort so you can edit; re-run `vcaias commit` after fixing.
- Press **`a`** to abort outright.
- Use `vcaias commit --force` to override a CRITICAL block (logged to `.vcaias/audit.log`).

If `docs.auto_generate_on_commit` is on (it is, by default) and the commit introduced a new module or feature, VCAIAS will offer to draft documentation for it after the commit succeeds.

## 4. (Optional) Create `.vcaias.yml`

For per-project settings, drop a `.vcaias.yml` at the root of your repo. The fastest way:

```bash
cp .vcaias.yml.example .vcaias.yml
```

Then edit it. A typical change is to switch the primary provider:

```yaml
ai:
  primary_provider: ollama
  fallback_order: [anthropic, openai]
```

Or to make blocking stricter:

```yaml
analysis:
  pre_commit:
    severity_threshold: low          # warn on everything
    max_findings_before_block: 1     # any HIGH finding blocks
```

The full schema is in [configuration.md](configuration.md).

## 5. Try the other commands

```bash
# Predict what will happen if you merge feature-x into your current branch
vcaias merge feature-x --predict

# Run a security-only scan on the whole tree
vcaias scan --full

# Generate a fresh README for an undocumented project
vcaias docs --generate
```

## 6. (Recommended) Add VCAIAS to your team

If you work on a team:

- **Commit `.vcaias.yml`** so everyone uses the same severity thresholds, license allowlist, and provider priority.
- **Don't commit API keys.** Read them from the environment via the `api_key_env` field in `.vcaias.yml`.
- **Wire it into CI** with `vcaias scan --full` as a separate gate, so you catch issues even if a developer skipped pre-commit.
- **Pin the version** in your `pyproject.toml` or `requirements-dev.txt` so everyone runs the same release.

## Where to next

- [CLI reference](cli.md) — every command and flag.
- [Configuration](configuration.md) — every `.vcaias.yml` option.
- [Modules → core](modules/core.md) — how the pre-commit, merge, scan, and docs pipelines actually work.
