# Contributing to VCAIAS

Thanks for your interest in contributing. VCAIAS is open-source and we welcome bug reports, fixes, new features, plugins, documentation improvements, and feedback.

This document is the practical guide.

## Ways to contribute

- **File a bug.** Open an issue with a minimal repro and the output of `vcaias --version` and `vcaias config show`.
- **Suggest a feature.** Open an issue describing the use case before opening a PR; this saves rework if the design needs discussion.
- **Send a pull request.** Bug fixes, performance improvements, new languages, new providers, new security rules — all welcome.
- **Write a plugin.** If your idea is a self-contained extension, ship it as a plugin (see [`docs/plugin-development.md`](docs/plugin-development.md)) rather than upstream. Plugins keep the core small.
- **Improve documentation.** Typo fixes welcome, larger restructures welcome too — open an issue first if it's a major rewrite.

## Development setup

You need Python 3.11+ and Git 2.30+.

```bash
git clone https://github.com/<your-org>/vcaias.git
cd vcaias
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -e ".[all,dev]"
```

Verify everything works:

```bash
pytest                            # all tests should pass
ruff check src tests              # linter, no warnings
mypy src                          # type-check, no errors
vcaias --help                     # CLI is wired correctly
```

## Running tests

```bash
pytest                            # full suite
pytest tests/unit                 # unit tests only (fast)
pytest tests/integration          # integration tests (uses temp git repos)
pytest --cov=vcaias --cov-report=term-missing
```

The coverage gate in `pyproject.toml` is set to 80% — please don't lower it without discussion.

We use `pytest-asyncio` in auto mode, so `async def test_…` functions are picked up automatically.

For tests that exercise AI provider calls, use the mock provider in `tests/conftest.py` rather than making real API calls.

## Code style

- **Linting:** `ruff` (config in `pyproject.toml`). Run `ruff check src tests` and `ruff format src tests`.
- **Types:** `mypy --strict`. New code should be fully typed.
- **Line length:** 100.
- **Commit messages:** Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`). VCAIAS itself can suggest these via `vcaias commit`.

## Architectural guidelines

A few conventions to keep the codebase coherent:

- **Use the existing exception types** in `utils/errors.py`. Don't invent new top-level exceptions; subclass `VcaiasError` if you really need a new one.
- **All AI calls go through the `ProviderRegistry`.** Don't import an SDK directly outside `ai/providers/`.
- **All cache access goes through `AnalysisCache`.** Don't read or write to the SQLite store directly outside `cache/`.
- **All Git plumbing goes through `VcaiasRepo`.** Don't shell out to `git` outside `git/passthrough.py`.
- **Hooks are read-only.** Plugin hooks observe and notify; they do not mutate findings or block the pipeline.
- **Async for I/O, sync for everything else.** LLM calls, OSV.dev queries, network calls → `async`. Tree-sitter, hashing, file I/O → sync.

## Adding a new language

1. Add the language to `analysis/language_support.py`'s `default_registry` (extensions + grammar loader).
2. Add a unit test under `tests/unit/analysis/test_language_support.py`.
3. Update [`docs/modules/analysis.md`](docs/modules/analysis.md)'s language table.

## Adding a new AI provider

In-tree (for first-party providers):

1. Add `src/vcaias/ai/providers/<name>.py` implementing `AIProvider`.
2. Register it in `ai/registry.py`.
3. Add it to `pyproject.toml`'s `[ai]` extra.
4. Add unit tests under `tests/unit/ai/test_providers.py` against a mocked HTTP layer.
5. Document it in [`docs/configuration.md`](docs/configuration.md) and [`docs/modules/ai.md`](docs/modules/ai.md).

Out-of-tree: ship it as a plugin (see [`docs/plugin-development.md`](docs/plugin-development.md)). This is preferred for niche providers.

## Adding a security rule (built-in)

Custom user rules go in `.vcaias.yml`. To ship a rule with VCAIAS itself:

1. Add it to the appropriate Semgrep ruleset, or to `analysis/rules_engine.py` if it's a regex/AST pattern that doesn't fit Semgrep.
2. Add tests under `tests/integration/`.
3. Document it.

## Pull request process

1. **Fork** the repo and branch from `main`.
2. Make your change. Keep PRs focused — one concern per PR.
3. Add or update tests. New behavior needs new tests.
4. Run the full check locally:
   ```bash
   pytest && ruff check src tests && mypy src
   ```
5. Update documentation — `docs/`, `README.md`, `CHANGELOG.md` (under "Unreleased"), as appropriate.
6. Open the PR. Describe what changed and why. Link the issue if there is one.
7. Address review comments. Squash if asked.

## Reporting a security vulnerability

Please **do not** open a public issue for security problems. Instead, follow the security policy in `SECURITY.md` (or email the maintainers — see the repository profile). We aim to acknowledge reports within 48 hours.

## Release process

Maintainers only. Outline:

1. Move `Unreleased` items in `CHANGELOG.md` under a new `[X.Y.Z]` heading with today's date.
2. Bump `version` in `pyproject.toml`.
3. Tag: `git tag vX.Y.Z && git push --tags`.
4. CI publishes to PyPI.

## License

By contributing, you agree that your contributions will be licensed under the MIT License (see [`LICENSE`](LICENSE)).
