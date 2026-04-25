# Testing

VCAIAS ships with a two-tier test suite — **unit** tests for pure logic and **integration** tests that exercise real Git repositories. Both run under `pytest` and share the fixtures defined in `tests/conftest.py`.

This page is for people who want to **run the tests** (contributors, CI maintainers) or **write new tests** (anyone adding functionality).

## Layout

```
tests/
├── conftest.py            # shared fixtures (temp repos, mock AI providers, helpers)
├── fixtures/
│   ├── sample_configs/    # .vcaias.yml examples for config-loader tests
│   └── sample_diffs/      # diff snippets for static-analysis tests
├── unit/
│   ├── ai/                # prompt-builder, response-parser, registry
│   ├── analysis/          # tree-sitter, bandit, semgrep, rules, CVE, license
│   ├── test_branches.py
│   ├── test_cache.py
│   ├── test_config_loader.py
│   ├── test_diff_analyzer.py
│   ├── test_findings.py
│   ├── test_merge_predictor.py
│   ├── test_merge_sim.py
│   ├── test_plugins.py
│   ├── test_prompt_builder.py
│   ├── test_response_parser.py
│   └── test_severity.py
└── integration/
    ├── test_cli_commands.py
    ├── test_doc_generation.py
    ├── test_git_passthrough.py
    ├── test_merge_prediction.py
    └── test_pre_commit_pipeline.py
```

## Running the suite

Install the dev extras once:

```bash
pip install -e ".[all,dev]"
```

Then:

```bash
pytest                          # everything
pytest tests/unit               # unit only (fast)
pytest tests/integration        # integration only
pytest tests/unit/ai            # a single subfolder
pytest tests/unit/test_cache.py # a single file
pytest -k "merge"               # anything with "merge" in the name
pytest -x                       # stop at the first failure
pytest -v                       # verbose names, helpful in CI logs
```

### With coverage

```bash
pytest --cov=vcaias --cov-report=term-missing
pytest --cov=vcaias --cov-report=html
# open htmlcov/index.html
```

The coverage gate is set in `pyproject.toml`:

```toml
[tool.coverage.report]
fail_under = 80
```

Please do not lower it without discussion. `src/vcaias/ai/providers/*` is excluded because those files are just SDK wrappers and testing them requires live API keys; the contract they implement is tested via `MockProvider`.

### Async tests

`pyproject.toml` sets `asyncio_mode = "auto"`, so:

```python
async def test_orchestrator_runs_ai_and_static_in_parallel(...):
    ...
```

…is picked up without needing `@pytest.mark.asyncio`.

## Key fixtures

Everything below is in `tests/conftest.py`. You can list them at any time with `pytest --fixtures`.

### Git-repo fixtures

| Fixture | What you get |
|---|---|
| `tmp_git_repo` | A throwaway `pygit2.Repository` with one initial commit. |
| `tmp_empty_repo` | A throwaway repo with no commits. |
| `vcaias_repo` | A `VcaiasRepo` wrapping `tmp_git_repo` — the high-level API. |
| `stage_file` | Helper: `stage_file("src/a.py", "…")` writes and stages a file in one call. |
| `commit_all` | Helper: `commit_all("msg")` commits everything in the workdir. |
| `branch_builder` | `BranchBuilder` object for scripting branch histories (create, checkout, commit, delete). |

The repos are created under `tmp_path`, so pytest cleans them up after each test.

### AI-provider fixtures

Every AI call in VCAIAS goes through `ProviderRegistry`, and every test that needs a "fake LLM" goes through `MockProvider`. Do **not** call real AI providers in tests.

```python
def test_something(registry_with_mock):
    registry, mock = registry_with_mock
    # registry is a ProviderRegistry with `mock` as its primary
    # mock.call_count, mock.last_messages are available for asserting

def test_specific_response(mock_provider_factory):
    mock = mock_provider_factory(
        findings=[{"id": "F1", "category": "bug", "severity": "high", ...}],
    )
    # mock.complete(...) returns a JSON payload containing those findings
```

To simulate a failing provider:

```python
mock = mock_provider_factory([], should_fail=True)
# mock.complete(...) raises AIProviderError
```

This is how `test_registry_falls_back_on_error` tests the primary → fallback chain.

### Fixture paths

| Fixture | Points at |
|---|---|
| `fixtures_dir` | `tests/fixtures/` |
| `sample_configs_dir` | `tests/fixtures/sample_configs/` |

Use these when you need to load a `.vcaias.yml` example rather than constructing one in Python.

## Writing a unit test

A unit test should have no network access, no subprocess calls that touch the user's environment, and no hidden global state. The pattern:

```python
# tests/unit/ai/test_my_change.py
import pytest

from vcaias.ai.prompt_builder import build_pre_commit_messages


def test_prompt_includes_file_path():
    messages = build_pre_commit_messages(
        file_contexts=[{"path": "src/a.py", "diff": "…"}],
    )
    # exactly one system + one user message
    assert len(messages) == 2
    assert "src/a.py" in messages[1].content
```

Keep the test focused. One behavior per test, one assertion per behavior where practical. Tests run fastest — and fail most helpfully — when they fail for exactly one reason.

## Writing an integration test

Integration tests get a real repo. They exercise the orchestrators end-to-end:

```python
# tests/integration/test_my_flow.py
import pytest

from vcaias.core.pre_commit import PreCommitPipeline
from vcaias.config.loader import load_config


async def test_pre_commit_blocks_on_critical(
    vcaias_repo, stage_file, registry_with_mock,
):
    registry, mock = registry_with_mock
    # Seed a canned AI response that includes a CRITICAL finding
    mock._response_content = (
        '{"findings":[{"id":"F1","category":"security","severity":"critical",'
        '"title":"SQL injection","description":"…","file_path":"app.py",'
        '"line_start":1,"line_end":1}]}'
    )

    stage_file("app.py", "# malicious-looking code")

    cfg = load_config(project_dir=vcaias_repo.workdir)
    pipeline = PreCommitPipeline(repo=vcaias_repo, config=cfg)

    result = await pipeline.run()
    assert result.should_block is True
```

Guidelines for integration tests:

- **Always** go through `tmp_git_repo` or `vcaias_repo`. Do not touch the real filesystem.
- **Always** inject a `MockProvider` for AI. Tests that hit real APIs are flaky and expensive.
- **Never** call `run_git_passthrough` with anything destructive (`reset --hard`, `push -f`); the passthrough layer itself should be tested with a mocked `subprocess.run`.

## Adding a new language test

When you add a language to `analysis/language_support.py`:

1. Add a unit test under `tests/unit/analysis/` that verifies the file extension is recognized.
2. Add a small source snippet to `tests/fixtures/sample_diffs/` so parsing and function extraction can be tested.
3. Assert the grammar is loaded and at least one function is extracted.

## Adding a new AI provider test

For a new built-in provider under `ai/providers/`:

1. Mock the upstream SDK with `pytest`'s `monkeypatch`.
2. Test the `complete()` method with both success and failure paths.
3. Test the timeout path (the registry's responsibility, but the provider shouldn't swallow `asyncio.TimeoutError`).

Do **not** add a test that hits the real API. Those belong in an optional, manually-triggered test module outside the default collection.

## Linting and type-checking

The suite is not the only gate:

```bash
ruff check src tests            # lints
ruff format --check src tests   # formatter gate
mypy src                        # strict mode (configured in pyproject.toml)
```

PRs are expected to be clean for all three. See [CONTRIBUTING.md](../CONTRIBUTING.md#code-style).

## CI recipe

A minimal GitHub Actions config to run the whole thing:

```yaml
name: tests
on: [push, pull_request]
jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [ubuntu-latest, macos-latest, windows-latest]
        python: ["3.11", "3.12", "3.13"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python }}
      - run: pip install -e ".[all,dev]"
      - run: ruff check src tests
      - run: mypy src
      - run: pytest --cov=vcaias --cov-report=xml
      - uses: codecov/codecov-action@v4
        if: matrix.os == 'ubuntu-latest' && matrix.python == '3.11'
```

Real CI is not checked in yet — the snippet above is the recommended starting point.
