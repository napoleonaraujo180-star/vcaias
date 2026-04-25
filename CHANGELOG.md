# Changelog

All notable changes to VCAIAS will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Nothing yet.

## [0.1.0] — 2026-04-22

The first public alpha release. Phase 1 of the roadmap is complete: the core CLI,
pre-commit analysis, merge prediction, security scanning, AI documentation
generation, and the plugin system are all functional.

### Added

#### CLI
- `vcaias commit` — pre-commit AI + static analysis pipeline with interactive
  proceed/amend/abort prompts.
- `vcaias merge` and `vcaias merge --predict <branch>` — pre-merge conflict
  prediction with risk scoring.
- `vcaias scan [--staged|--full]` — standalone security scanner.
- `vcaias docs generate / update / --scope <path>` — AI documentation generator.
- `vcaias config get / set / show` — configuration inspection and editing.
- Transparent passthrough of all unrecognized commands to the system `git` binary,
  preserving stdin/stdout/stderr/exit code/environment.

#### Core analysis
- `AnalysisOrchestrator` — runs static + AI analysis in parallel with caching,
  confidence scoring, and deduplication.
- `PreCommitPipeline` — staged-file extraction, blocking decision, severity
  thresholds, `--force` override (logged to `.vcaias/audit.log`).
- `MergePredictor` — three-layer conflict detection (textual via pygit2,
  structural via tree-sitter, semantic via LLM) with `RiskLevel` scoring and
  branch divergence analysis.
- `SecurityScanner` — composite scanner (Bandit, Semgrep, custom rules,
  CVE/OSV.dev, license check) with optional AI augmentation.
- `DocGenerator` — post-commit and standalone documentation generation with
  optional interactive Q&A and Rich diff preview.
- `Finding`, `AnalysisReport`, `Severity`, `FindingCategory`, `BlockDecision`
  shared models.

#### AI provider abstraction
- `AIProvider` ABC with async `complete()` interface.
- Built-in providers: Anthropic Claude (default primary), OpenAI GPT, Ollama
  (local).
- `ProviderRegistry` with primary → fallback chain and graceful degradation when
  all providers fail.
- Prompt templates for pre-commit, merge, security, and documentation tasks.
- JSON-mode response parsing with regex fallback.
- Heuristic confidence scoring.

#### Static analysis
- Tree-sitter integration with grammars for Python, JavaScript, TypeScript,
  Java, Go, Rust, C, and C++.
- `LanguageRegistry` for extension → grammar mapping.
- Bandit subprocess runner (Python).
- Semgrep subprocess runner (OWASP Top Ten + secret detection).
- Custom regex rules engine driven from `.vcaias.yml`.
- Async OSV.dev CVE checker for `requirements.txt`, `pyproject.toml`,
  `package.json`, `go.mod`, `Cargo.toml`.
- License compliance checker with configurable allowlist.

#### Git integration
- `VcaiasRepo` wrapper around `pygit2.Repository` with `.discover()` walk-up.
- Staged file extraction with diff hunks; >512 KB files skipped.
- Branch reference / divergence / merge-base helpers.
- In-memory dry-run merge simulation via `pygit2.merge_trees()` (no working-tree
  side effects).

#### Configuration
- 3-tier YAML config: project `.vcaias.yml` > user > built-in defaults.
- Pydantic v2 schema for all config sections.
- Deep-merge for dicts, replace for lists.
- `.vcaias.yml.example` shipped with sensible defaults.

#### Cache
- SQLite-backed analysis cache at `<repo>/.vcaias/cache.db`.
- Content-hash + config-hash keying.
- TTL-based expiration (default 24h).
- WAL mode for concurrent access.

#### Plugins
- Entry-point discovery under the `vcaias.plugins` group.
- Three plugin types: `VcaiasPlugin` (lifecycle hooks), `LanguagePlugin`,
  `AIProviderPlugin`.
- Hooks: `on_pre_commit`, `on_merge_predict`, `on_security_scan`,
  `on_doc_generate` (read-only, exception-isolated).

#### Utilities
- `VcaiasError` exception hierarchy.
- Hashing, timing, and structured logging helpers.

### Documentation
- Full README, `docs/` folder with module-level pages, configuration reference,
  CLI reference, architecture overview, testing guide, troubleshooting, and
  plugin-development guide.
- `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`.

### Known limitations
- License checker covers only the most common licenses; complex SPDX
  expressions are not yet parsed.
- Custom rules engine is regex-only; full AST-based DSL is planned.
- Web dashboard, natural-language repo querying, and refactoring suggestions
  are deferred to Phase 2 / Phase 3.

[Unreleased]: https://github.com/your-org/vcaias/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/your-org/vcaias/releases/tag/v0.1.0
