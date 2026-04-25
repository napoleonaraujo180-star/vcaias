# VCAIAS Documentation

Welcome. This folder contains the full user and developer documentation for **VCAIAS — Version Control AI-Assisted System**.

If you have not read it yet, the [project README](../README.md) is the best starting point: it covers what VCAIAS is, why it exists, and the 30-second install + quick-start.

## Suggested reading order

If you are **new to VCAIAS**, read in this order:

1. [Getting started](getting-started.md) — install, set up API keys, run your first analyzed commit.
2. [CLI reference](cli.md) — every command, every flag, with examples.
3. [Configuration](configuration.md) — every option in `.vcaias.yml`.
4. [Troubleshooting](troubleshooting.md) — when something goes wrong.

If you are **integrating VCAIAS into a team or CI pipeline**, also read:

- [Architecture](architecture.md) — the 30-second picture, end-to-end.
- [Configuration](configuration.md) — severity thresholds, blocking behavior, license allowlists.
- [Modules → core](modules/core.md) — to understand what each pipeline does and where to tune it.
- [Modules → ai](modules/ai.md) — to pick a provider strategy that fits your privacy and cost constraints.

If you want to **extend VCAIAS** (new language, new provider, custom rules):

- [Plugin development guide](plugin-development.md) — start here.
- [Modules → plugins](modules/plugins.md) — the plugin interfaces in detail.
- [Modules → analysis](modules/analysis.md) — for custom security rules and language support.
- [Testing](testing.md) — fixtures, MockProvider, and the unit/integration split.

## Documentation map

### Top-level guides

- [Getting started](getting-started.md) — install to first commit in 5 minutes.
- [CLI reference](cli.md) — `commit`, `merge`, `scan`, `docs`, `config`, passthrough.
- [Configuration](configuration.md) — every `.vcaias.yml` option.
- [Architecture](architecture.md) — end-to-end system overview.
- [Testing](testing.md) — running and writing tests.
- [Troubleshooting](troubleshooting.md) — common issues and fixes.
- [Plugin development guide](plugin-development.md) — build and ship a plugin.

### Module documentation

VCAIAS is organized into nine modules under `src/vcaias/`. Each one has a dedicated page:

- [`core/`](modules/core.md) — the analysis, pre-commit, merge, security, and documentation orchestrators.
- [`ai/`](modules/ai.md) — the LLM provider abstraction, registry, prompt builder, and response parser.
- [`analysis/`](modules/analysis.md) — tree-sitter parsing, Bandit, Semgrep, custom rules, CVE and license checks.
- [`git/`](modules/git.md) — the pygit2 repository wrapper, staging, branching, merge simulation, and passthrough.
- [`config/`](modules/config.md) — the 3-tier configuration loader and Pydantic schema.
- [`cache/`](modules/cache.md) — SQLite-backed analysis cache.
- [`plugins/`](modules/plugins.md) — plugin interfaces, discovery, and lifecycle.
- [`utils/`](modules/utils.md) — errors, hashing, timing, logging.

The `cli/` module is documented in [cli.md](cli.md) rather than under `modules/` because it is the primary user-facing surface.

## Conventions used in these docs

- **`vcaias <subcommand>`** — a CLI invocation. Run it in a shell.
- **`module.path`** — a Python import path inside the `vcaias` package.
- **`.vcaias.yml`** — your project-level configuration file.
- **`CRITICAL` / `HIGH` / `MEDIUM` / `LOW` / `INFO`** — severity levels. `CRITICAL` is the only level that blocks commits by default.

## Getting help

- **Bug or feature request?** Open an issue on the GitHub repository.
- **Security issue?** See [`SECURITY.md`](../SECURITY.md). Please do not open a public issue for security reports.
- **Question about contributing?** See [`CONTRIBUTING.md`](../CONTRIBUTING.md).
- **Stuck on something operational?** Start with [Troubleshooting](troubleshooting.md).
