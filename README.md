# VCAIAS

**Version Control AI-Assisted System** — an AI-augmented Git wrapper that catches bugs, predicts merge conflicts, scans for security issues, and writes documentation, all from inside your normal Git workflow.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Status: Alpha](https://img.shields.io/badge/status-alpha-orange.svg)](#project-status)

> VCAIAS is a drop-in `git` replacement. Anything `git` does, `vcaias` does. The four commands `commit`, `merge`, `scan`, and `docs` add an AI layer on top.

---

## Table of contents

- [Why VCAIAS?](#why-vcaias)
- [Features](#features)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Documentation](#documentation)
- [Project status](#project-status)
- [Contributing](#contributing)
- [License](#license)

---

## Why VCAIAS?

Traditional version control is passive: it stores history, but it does not help you write better code. VCAIAS treats version control as a checkpoint where intelligence belongs. Before code enters the repo, before a branch gets merged, before a vulnerability slips through, VCAIAS analyzes what is happening and tells you what it found.

Concretely, that means:

- **Catch defects pre-commit.** Bugs, race conditions, off-by-ones, type mismatches — flagged before they hit `main`.
- **Predict merges before you do them.** Both textual *and* semantic conflicts (two devs changing the same function in incompatible ways) are surfaced ahead of time.
- **Scan for security on every commit.** OWASP patterns, hardcoded secrets, vulnerable dependencies (CVEs from OSV.dev), and license violations.
- **Generate docs you didn't have to write.** New project, new module, or new feature? VCAIAS drafts the README or feature page after the commit and lets you review it.

It runs locally, ships as a single CLI, supports any Git remote, and falls back gracefully when AI providers are unreachable.

## Features

| Command | What it does |
|---|---|
| `vcaias commit` | Pre-commit AI + static analysis pipeline. Blocks on critical issues, prompts on warnings. |
| `vcaias merge --predict <branch>` | Predicts textual + semantic merge conflicts and assigns a risk score. |
| `vcaias scan` | Standalone security scan (Bandit, Semgrep, custom rules, CVE/OSV, license check). |
| `vcaias docs` | AI-generated documentation for new projects, modules, or features. |
| `vcaias <anything else>` | Forwarded to the system `git` binary unchanged. |

Plus:

- **Multi-provider AI** with automatic fallback: Anthropic Claude → OpenAI GPT → Ollama (local).
- **Plugin architecture** for new languages, AI providers, and lifecycle hooks.
- **SQLite-backed cache** by content hash; unchanged files skip re-analysis.
- **3-tier YAML configuration**: project `.vcaias.yml` overrides user, which overrides built-in defaults.

## Installation

VCAIAS requires Python 3.11+, Git 2.30+, and works on Linux, macOS, and Windows.

The recommended way to install is with [`pipx`](https://pypa.github.io/pipx/), which keeps VCAIAS isolated from your other Python tools:

```bash
pipx install "vcaias[all]"
```

Or with plain `pip`:

```bash
pip install "vcaias[all]"
```

The `[all]` extra installs the AI provider SDKs and the static-analysis tooling. If you want a leaner install, pick what you need:

```bash
pip install vcaias                # core only (git passthrough + config)
pip install "vcaias[ai]"          # adds Anthropic / OpenAI / Ollama clients
pip install "vcaias[analysis]"    # adds tree-sitter, Bandit
pip install "vcaias[all]"         # everything
```

Verify the install:

```bash
vcaias --help
vcaias status      # forwarded to `git status`
```

### From source

```bash
git clone https://github.com/napoleonaraujo180-star/vcaias.git
cd vcaias
pip install -e ".[all,dev]"
pytest
```

### API keys

To use cloud AI providers, set the relevant environment variable(s):

```bash
export ANTHROPIC_API_KEY=sk-ant-...
export OPENAI_API_KEY=sk-...
```

For fully offline use, install [Ollama](https://ollama.com/) and pull a code model:

```bash
ollama pull codellama:13b
```

Then point VCAIAS at Ollama as the primary provider in `.vcaias.yml` (see [Configuration](#configuration)).

## Quick start

Inside any Git repository:

```bash
# 1. Stage some changes
git add src/payment.py

# 2. Commit through VCAIAS — runs analysis, then commits
vcaias commit -m "feat: add payment processor"
```

What happens under the hood:

1. VCAIAS extracts your staged diff.
2. It runs static analysis (tree-sitter, Bandit) and an AI pass in parallel.
3. Findings are deduplicated, confidence-scored, and ranked by severity.
4. If anything CRITICAL is found, the commit is blocked (use `--force` to override; the override is logged to `.vcaias/audit.log`).
5. Otherwise it shows you the report and prompts: **[P]roceed / [E]dit/amend / [A]bort**.
6. After a successful commit, if `docs.auto_generate_on_commit` is on, it offers to draft documentation for any new modules or features it detected.

A few more useful invocations:

```bash
# See what would happen if you merged feature-x into your current branch
vcaias merge feature-x --predict

# Run a security scan on the whole working tree (not just staged files)
vcaias scan --full

# Generate or refresh project documentation
vcaias docs --generate
vcaias docs --update
vcaias docs --scope src/auth
```

## Configuration

VCAIAS looks for configuration in three places, in order of precedence:

1. **Project**: `./.vcaias.yml` (and parents — like `.git`)
2. **User**: `~/.config/vcaias/config.yml` on Unix, `%APPDATA%/vcaias/config.yml` on Windows
3. **Built-in defaults**

To get started, copy the example config into your repo:

```bash
cp .vcaias.yml.example .vcaias.yml
```

A minimal `.vcaias.yml` that switches to OpenAI as the primary provider:

```yaml
ai:
  primary_provider: openai
  fallback_order: [anthropic, ollama]

analysis:
  pre_commit:
    severity_threshold: high   # only warn at HIGH+; block stays at CRITICAL
```

The full schema and every option are documented in [`docs/configuration.md`](docs/configuration.md).

## Documentation

Everything beyond this README lives in the [`docs/`](docs/) folder.

| Page | Read this for |
|---|---|
| [`docs/index.md`](docs/index.md) | Documentation index and reading order |
| [`docs/getting-started.md`](docs/getting-started.md) | Install, first commit, first scan, first prediction |
| [`docs/cli.md`](docs/cli.md) | Reference for `commit`, `merge`, `scan`, `docs`, `config`, and Git passthrough |
| [`docs/configuration.md`](docs/configuration.md) | Every `.vcaias.yml` setting explained |
| [`docs/architecture.md`](docs/architecture.md) | End-to-end system overview — how all the modules fit together |
| [`docs/testing.md`](docs/testing.md) | How to run and write tests, fixtures and mocks |
| [`docs/troubleshooting.md`](docs/troubleshooting.md) | Common problems and fixes |
| [`docs/plugin-development.md`](docs/plugin-development.md) | Step-by-step guide to building a plugin |
| [`docs/modules/core.md`](docs/modules/core.md) | The analysis, pre-commit, merge, security, and docs orchestrators |
| [`docs/modules/ai.md`](docs/modules/ai.md) | How the LLM provider abstraction works (and how to swap providers) |
| [`docs/modules/analysis.md`](docs/modules/analysis.md) | Tree-sitter, Bandit, Semgrep, custom rules, CVE/license checks |
| [`docs/modules/git.md`](docs/modules/git.md) | The pygit2-based repository, staging, branching, and merge-sim layer |
| [`docs/modules/config.md`](docs/modules/config.md) | The 3-tier config loader and Pydantic schema |
| [`docs/modules/cache.md`](docs/modules/cache.md) | The SQLite analysis cache |
| [`docs/modules/plugins.md`](docs/modules/plugins.md) | Using and writing plugins |
| [`docs/modules/utils.md`](docs/modules/utils.md) | Errors, hashing, timing, logging |

## Project status

VCAIAS is in **alpha** (v0.1.0). Phase 1 of the roadmap — core CLI, pre-commit analysis, merge prediction, security scanning, and AI documentation generation — is complete. Phase 2 (refactoring suggestions, code-review summaries, test-gap analysis) and Phase 3 (web dashboard, natural-language repo querying) are on the way.

See [`CHANGELOG.md`](CHANGELOG.md) for what shipped.

## Contributing

Contributions are very welcome. If you want to add a language, a provider, a security rule, or just fix a bug, start with [`CONTRIBUTING.md`](CONTRIBUTING.md).

The fastest path to a first PR:

```bash
git clone https://github.com/napoleonaraujo180-star/vcaias.git
cd vcaias
pip install -e ".[all,dev]"
pre-commit install   # optional but recommended
pytest
```

## License

VCAIAS is released under the [MIT License](LICENSE).
