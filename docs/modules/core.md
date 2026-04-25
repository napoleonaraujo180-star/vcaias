# `core/` — orchestrators and domain models

The `core` module is where VCAIAS does its actual work. The CLI commands are thin wrappers; the real logic lives here.

There are six things to know about:

| File | Responsibility |
|---|---|
| `analysis.py` | The general-purpose orchestrator that runs static + AI analysis in parallel and merges the results. |
| `pre_commit.py` | The end-to-end pre-commit pipeline (called by `vcaias commit`). |
| `merge_predictor.py` | The merge-prediction engine (called by `vcaias merge`). |
| `security_scanner.py` | The composite security scanner (called by `vcaias scan` and inside the pre-commit pipeline). |
| `doc_generator.py` | The AI documentation generator (called by `vcaias docs` and post-commit). |
| `findings.py` + `severity.py` + `diff_analyzer.py` | The shared data models and helpers everything above produces. |

## How `AnalysisOrchestrator` works

`AnalysisOrchestrator` is the workhorse. Given a list of staged files, it:

1. Computes a content + config hash for each file.
2. Looks each one up in the SQLite cache. Cache hits return immediately.
3. For each cache miss, it kicks off two async tasks:
   - **Static analysis** — tree-sitter parse, complexity, Bandit (Python).
   - **AI analysis** — sends the diff (not the whole file) to the primary provider via `ProviderRegistry.complete_with_fallback()`, with an 8-second timeout.
4. Awaits both via `asyncio.gather`.
5. Merges findings from both sources into a single list.
6. Applies `confidence.apply_confidence_scores()` — boosts findings that both sources agreed on, penalizes vague ones.
7. Deduplicates by `(file, line, category, title)`.
8. Caches the final result.
9. Returns an `AnalysisReport`.

If the AI call fails or times out, the orchestrator logs a warning and proceeds with static-only results. Pre-commit will not block on AI failures alone.

## How `PreCommitPipeline` works

`PreCommitPipeline` wraps the orchestrator with the staged-file extraction and the blocking decision:

1. `VcaiasRepo.discover()` finds the repo.
2. `staging.list_staged_files()` returns the changed files (skipping anything > 512 KB).
3. The orchestrator runs.
4. The security scanner runs on the staged files.
5. `severity.evaluate_blocking()` produces a `BlockDecision`:
   - `CRITICAL` → blocked.
   - More than `max_findings_before_block` `HIGH` → blocked.
   - Otherwise → pass (with optional warnings).
6. Returns a `PreCommitResult` for the CLI to display and prompt on.

Severity defaults are configurable in `analysis.pre_commit` (see [configuration.md](../configuration.md#analysis)).

## How `MergePredictor` works

Three layers, fastest to slowest:

1. **Textual** — `git/merge_sim.py` calls `pygit2.merge_trees()` to find the same conflicts Git itself would find. Fast.
2. **Structural** — for files with no textual conflict, parses both versions with tree-sitter and looks for functions modified on both sides. Catches "we both changed `process_payment()` but in different ways" before merge time.
3. **Semantic** — sends the dual diffs to the LLM and asks if the changes conflict semantically. The slowest layer; toggleable via `merge.semantic_analysis`.

Outputs a `MergePrediction` with:

- A `RiskLevel` enum (`LOW` / `MEDIUM` / `HIGH` / `CRITICAL`).
- The list of textual conflicts with locations.
- Structural and semantic risks with explanations.
- Suggested resolution snippets where the LLM is confident.
- Branch divergence info: commits ahead/behind, oldest divergent commit, time since divergence.

## How `SecurityScanner` works

A composite scanner that orchestrates the analysis subsystems:

1. **Bandit** (`analysis/bandit_runner.py`) — Python rules.
2. **Semgrep** (`analysis/semgrep_runner.py`) — OWASP + secret detection.
3. **Custom rules** (`analysis/rules_engine.py`) — your `.vcaias.yml`-defined regex/AST patterns.
4. **CVE checker** (`analysis/cve_checker.py`) — async OSV.dev queries against parsed dependency manifests (`requirements.txt`, `pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`).
5. **License checker** (`analysis/license_checker.py`) — validates against `security.allowed_licenses`.
6. **AI augmentation** — if `security.ai_augmentation: true`, the LLM reviews the findings, filters likely false positives, and generates fix suggestions.

Returns a `SecurityScanResult`. CRITICAL findings cause a non-zero exit from `vcaias scan`, which makes it usable as a CI gate.

## How `DocGenerator` works

Two trigger modes (controlled by `docs.auto_generate_on_commit`):

- **Post-commit** — automatically runs after `vcaias commit` if a new module/feature was detected. `DocTrigger.NEW_PROJECT`, `DocTrigger.NEW_FEATURE`, or `DocTrigger.UPDATE`.
- **Standalone** — invoked by `vcaias docs generate / update / --scope`.

The pipeline:

1. Tree-sitter extracts module structure: classes, functions, signatures, dependencies, entry points.
2. Decides what kind of doc to write (README, feature page, changelog entry).
3. (If `docs.ask_context_questions: true`) asks up to `docs.max_questions` clarifying questions via Rich. Each is skippable.
4. Sends code structure + user context to the LLM.
5. Renders a Rich diff preview of the proposed change.
6. Prompts: **[A]ccept all / [E]dit in editor / [S]elect sections / [S]kip**.
7. Writes accepted content to disk.
8. (If `docs.auto_commit_docs: true`) commits the doc change as `docs: auto-generated documentation for <feature>`.

Existing docs are **patched, not overwritten** — the generator reads the current file and produces a diff.

Returns a `DocGenerationResult` describing what was written.

## Shared data models

### `Finding` (from `findings.py`)

The single representation of any issue, regardless of source:

| Field | Meaning |
|---|---|
| `id` | Unique within the report. |
| `category` | `bug`, `security`, `style`, `performance`, `complexity`, `dependency`, `license`. |
| `severity` | `critical`, `high`, `medium`, `low`, `info`. |
| `title` | Short summary. |
| `description` | Full explanation. |
| `file_path` | Where the finding lives. |
| `line_start`, `line_end` | Source range. |
| `suggestion` | Optional fix snippet. |
| `confidence` | 0.0–1.0, set by `ai/confidence.py`. |
| `source` | Which subsystem produced it (`tree_sitter`, `bandit`, `semgrep`, `ai`, `cve`, `license`, etc.). |
| `cwe_id` | Optional CWE identifier for security findings. |

### `AnalysisReport`

A list of `Finding`s plus aggregate statistics — counts per severity, files analyzed, time spent, cache hits.

### `BlockDecision` (from `severity.py`)

The blocking-logic output: `BLOCK` / `WARN` / `PASS`, plus the reason (which findings drove the decision).

## Where to tune behavior

| If you want to… | Look at… |
|---|---|
| Change which severities block | `analysis.pre_commit.severity_threshold` and `max_findings_before_block` in `.vcaias.yml`. |
| Change how aggressively merge prediction runs | `merge.semantic_analysis` (off makes it much faster). |
| Add custom security rules | `security.custom_rules` in `.vcaias.yml`. |
| Skip the AI pass entirely | `vcaias commit --no-ai`, or `ai.enabled: false`. |
| Change cache TTL | `analysis.cache.ttl_hours`. |
| Disable post-commit docs | `docs.auto_generate_on_commit: false`, or `vcaias commit --no-docs`. |
