# Architecture

This page walks through how the pieces fit together. Each module has its own page under `docs/modules/`; this page explains the end-to-end flow and the architectural decisions behind it.

## The 30-second picture

```
┌─────────────────────────────────────────────────────────────┐
│                       vcaias CLI (cli/)                     │
│       commit   merge   scan   docs   config   <passthrough> │
└─────┬──────────┬──────────┬──────────┬───────────┬──────────┘
      │          │          │          │           │
      ▼          ▼          ▼          ▼           ▼
┌──────────┐ ┌────────┐ ┌─────────┐ ┌──────┐ ┌─────────┐
│ pre_     │ │ merge_ │ │security_│ │ doc_ │ │ config  │
│ commit   │ │predict │ │ scanner │ │ gen  │ │ loader  │
└────┬─────┘ └───┬────┘ └────┬────┘ └──┬───┘ └─────────┘
     │           │           │          │
     ▼           ▼           ▼          ▼
┌─────────────────────────────────────────────┐
│            AnalysisOrchestrator             │
│        (core/analysis.py — the hub)         │
└──┬──────────────┬──────────────┬────────────┘
   │              │              │
   ▼              ▼              ▼
┌────────┐   ┌─────────┐   ┌──────────┐
│  AI    │   │ static  │   │  cache   │
│(ai/…)  │   │(analysis│   │ (SQLite) │
│        │   │     /…) │   │          │
└────────┘   └─────────┘   └──────────┘
                  │
                  ▼
             ┌─────────┐
             │  git/   │
             │pygit2 + │
             │passthru │
             └─────────┘
```

Every CLI command is a thin shell. The real logic lives in `core/` orchestrators. Those orchestrators call into three capability modules — `ai/`, `analysis/`, `cache/` — and a Git integration layer, `git/`. Configuration and plugins wrap the whole thing.

## The commit flow, end to end

`vcaias commit -m "..."` is the most complete example, because it exercises almost every subsystem.

```
CLI (cli/commit.py)
 │
 ├─► VcaiasRepo.discover()                    git/repository.py
 │   └─► walks up from cwd, finds .git
 │
 ├─► load_config(project_dir)                 config/loader.py
 │   └─► merges defaults ⟵ user ⟵ project
 │
 ├─► PreCommitPipeline(repo, config).run()    core/pre_commit.py
 │    │
 │    ├─► list_staged_files(repo)             git/staging.py
 │    │   └─► returns StagedFile[] with diffs (>512KB skipped)
 │    │
 │    ├─► AnalysisOrchestrator.analyze(files) core/analysis.py
 │    │    │
 │    │    ├─► for each file:
 │    │    │   ├─► AnalysisCache.get(hash)    cache/analysis_cache.py
 │    │    │   │   └─► cache hit? return cached AnalysisReport
 │    │    │   │
 │    │    │   └─► asyncio.gather(
 │    │    │         static_analysis(file),  ──► analysis/*
 │    │    │         ai_analysis(file)       ──► ai/registry.py
 │    │    │                                      └─► primary → fallback
 │    │    │       )
 │    │    │
 │    │    ├─► dedupe + confidence scoring   ai/confidence.py
 │    │    └─► cache.put(hash, report)
 │    │
 │    ├─► SecurityScanner.scan_files(files)   core/security_scanner.py
 │    │   └─► Bandit, Semgrep, custom rules, CVE, license, AI augmentation
 │    │
 │    └─► evaluate_blocking(report)           core/severity.py
 │        └─► returns BlockDecision {BLOCK | WARN | PASS}
 │
 ├─► Display report (Rich)
 │
 ├─► If BLOCK and not --force: exit 1
 │   If BLOCK and --force:     log to .vcaias/audit.log, continue
 │   If WARN:                  prompt [P]roceed/[E]dit/[A]bort
 │   If PASS:                  continue
 │
 ├─► run_git_passthrough(["commit", "-m", msg])  git/passthrough.py
 │   └─► subprocess.run(["git", "commit", "-m", msg])
 │
 └─► run_post_commit_docs(...)                cli/docs_cmd.py
     └─► only if docs.auto_generate_on_commit: true
         └─► never blocks — commit has already happened
```

A few things are worth calling out in that diagram.

### 1. Two parallel tracks, one report

Static and AI analysis run as two coroutines inside `asyncio.gather`. The slower one sets the wall-clock. Static analysis usually finishes first (hundreds of ms), and the 8-second AI timeout caps the tail. If AI times out or fails, the orchestrator logs a warning and returns the static-only report — **pre-commit never blocks on an AI failure alone**.

### 2. Content-addressable caching

Each file's cache key is `SHA-256(file_content + serialized_config)`. Edit the file → cache miss. Edit `.vcaias.yml` (e.g., add a custom rule) → cache miss for everything. This is what lets repeated commits of the same file resolve in milliseconds.

### 3. Diffs, not whole files

When the AI pass runs, it receives diff hunks plus `analysis.pre_commit.context_lines` of surrounding context. Whole files never leave the machine unless you explicitly ask for it. This is both a privacy decision and a performance one — the model gets a focused prompt, the network round-trip is small.

### 4. pygit2 for analysis, subprocess for execution

`git/` has two personalities. Anything that needs programmatic Git access (staged files, diffs, merge simulation, branch divergence) uses pygit2 in-process. Anything that actually *changes the repo* (commit, merge, push) shells out to the system `git` binary, so custom hooks, credential helpers, GPG signing, submodules, and anything else the user configured all still work.

This split is core to the "drop-in replacement" promise: VCAIAS wraps git without trying to reimplement it.

### 5. Blocking is centralized

`core/severity.py::evaluate_blocking()` is the single source of truth for "does this commit proceed?" Three paths produce a `BlockDecision`:

- Any `CRITICAL` finding → `BLOCK`.
- More than `max_findings_before_block` `HIGH` findings → `BLOCK`.
- Otherwise → `WARN` (if there are findings) or `PASS`.

Every override of a block is logged to `.vcaias/audit.log` with a timestamp, action, and the IDs of the blocking findings. The log is append-only from VCAIAS's side.

## The merge flow

`vcaias merge <branch>` runs three layers, fastest to slowest:

1. **Textual** — `pygit2.merge_trees()` against the merge base. Catches exactly what `git merge` would catch. Sub-second.
2. **Structural** — for files with no textual conflict, tree-sitter parses both versions and compares function signatures. Catches "we both changed `process_payment()` but in different ways." Fast but bounded by file count.
3. **Semantic** — sends dual diffs to the LLM and asks whether the changes contradict each other at the meaning level. Slowest; toggleable via `merge.semantic_analysis`.

Crucially, the simulation is **entirely in memory**. Nothing is written to the working tree — you can run `vcaias merge --predict` while in the middle of unrelated work.

Result: a `MergePrediction` with `LOW`/`MEDIUM`/`HIGH`/`CRITICAL` risk, conflict list, suggested resolutions where the LLM is confident, and divergence stats (commits ahead/behind, days since divergence).

## The scan flow

`vcaias scan` is a thin wrapper around `SecurityScanner`. It decides scope (staged vs full), collects the file list, and delegates:

1. Bandit (`analysis/bandit_runner.py`) — Python.
2. Semgrep (`analysis/semgrep_runner.py`) — OWASP + secrets. Silently skipped if `semgrep` is not on PATH.
3. Custom rules (`analysis/rules_engine.py`) — user-defined regex from `.vcaias.yml`.
4. CVE checker (`analysis/cve_checker.py`) — async OSV.dev queries against parsed manifests.
5. License checker (`analysis/license_checker.py`) — allowlist comparison.
6. AI augmentation — filters false positives and writes fix suggestions.

The same `evaluate_blocking` is reused here, so a CRITICAL exits non-zero and CI stays consistent with local `vcaias commit` behavior.

## The docs flow

`vcaias docs --generate` / `--update` / `--scope <path>` and the post-commit auto-trigger share a pipeline:

1. Tree-sitter extracts module structure (classes, functions, imports).
2. The generator classifies the work: `NEW_PROJECT` / `NEW_FEATURE` / `UPDATE`.
3. Up to `docs.max_questions` clarifying questions are asked via Rich (each skippable).
4. The LLM drafts the doc.
5. A preview (full for new docs, diff for updates) is rendered.
6. The user accepts, edits in `$EDITOR`, or skips.
7. On accept, the file is written and optionally auto-committed.

Docs never block. They run *after* the commit and write files in response to explicit approval.

## Key architectural decisions

These are the decisions that shaped the repo. Any PR that reverses one should come with a design discussion first.

### All AI calls go through `ProviderRegistry`

No part of the codebase imports `anthropic` or `openai` directly. `ai/registry.py` is the only entry point for inference. This means fallback, timeout, and graceful degradation are implemented once, not six times — and provider plugins can drop in without touching callers.

### All cache access goes through `AnalysisCache`

Raw SQL against `cache.db` lives in `cache/store.py` only. The rest of the codebase asks `AnalysisCache.get/put(file_content, config)`. Changing the schema or moving to a different backend is a one-file change.

### All Git plumbing goes through `VcaiasRepo`

The rest of the codebase imports `VcaiasRepo`, not `pygit2`. This lets us mock Git operations in tests (`tests/conftest.py` sets up throwaway repos) and keeps repo-discovery semantics in one place.

### Plugin hooks are read-only

Plugins can observe any pipeline event (`on_pre_commit`, `on_merge_predict`, `on_security_scan`, `on_doc_generate`) but cannot mutate the findings list or the block decision. This keeps the trust model simple — users can install third-party plugins without those plugins being able to weaken VCAIAS's guarantees.

### Async for I/O, sync for everything else

LLM calls, OSV.dev queries, and other network I/O are `async`. Tree-sitter parsing, hashing, and file I/O are synchronous. The CLI enters asyncio at the orchestrator boundary (`asyncio.run(pipeline.run())`) and never again.

### Configuration is Pydantic all the way down

Every section of `.vcaias.yml` has a Pydantic model in `config/schema.py`. Invalid configs raise `ConfigError` with the field path, not mysterious `KeyError`s five function calls away.

## Where to go from here

- [Modules → core](modules/core.md) for the orchestrators in detail.
- [Modules → ai](modules/ai.md) for how provider selection and fallback work.
- [Modules → analysis](modules/analysis.md) for each static scanner.
- [Modules → git](modules/git.md) for the pygit2 / subprocess split.
- [Modules → cache](modules/cache.md) for the cache key scheme and TTL.
- [Modules → plugins](modules/plugins.md) for the hook contract.
