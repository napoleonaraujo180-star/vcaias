# CLI reference

VCAIAS exposes five top-level commands. Anything that is not one of these is forwarded directly to the system `git` binary, so `vcaias` is a complete drop-in for `git`.

| Command | Purpose |
|---|---|
| [`vcaias commit`](#vcaias-commit) | Stage-aware AI + static pre-commit analysis, then commit. |
| [`vcaias merge`](#vcaias-merge) | Merge with optional pre-merge prediction. |
| [`vcaias scan`](#vcaias-scan) | Standalone security scan. |
| [`vcaias docs`](#vcaias-docs) | AI documentation generation. |
| [`vcaias config`](#vcaias-config) | Inspect and edit configuration. |
| [`vcaias <anything else>`](#git-passthrough) | Forwarded to `git`. |

Run `vcaias --help` or `vcaias <command> --help` for the live flag list. This page describes intent and behavior.

Two top-level options apply to every command:

| Option | Effect |
|---|---|
| `-V`, `--version` | Print the VCAIAS version and exit. |
| `-v`, `--verbose` | Enable verbose logging for the rest of the invocation. |

---

## `vcaias commit`

```bash
vcaias commit -m "<message>" [--force] [--skip-ai] [git-options...]
```

The flagship command. Runs the pre-commit pipeline against your staged files and commits if it passes. Anything you pass after the recognized flags (`--amend`, `-S`, `--author`, etc.) is forwarded to `git commit` unchanged.

**What it does, step by step:**

1. Discovers the repo and reads your staged files (skipping anything > 512 KB).
2. Computes diffs and extracts the changed functions via tree-sitter.
3. Checks the SQLite cache by content hash — unchanged files are skipped.
4. Runs in parallel:
   - **Static analysis** — tree-sitter complexity, Bandit (Python), Semgrep (if configured).
   - **AI analysis** — sends the diff (not the whole file) to your primary LLM provider, with the timeout set by `ai.timeout_seconds` (8 seconds by default).
5. Merges results, dedupes findings, applies confidence scoring.
6. Classifies by severity: `CRITICAL` / `HIGH` / `MEDIUM` / `LOW` / `INFO`.
7. **Blocking decision:**
   - Any `CRITICAL` → blocked. Override with `--force` (logged to `.vcaias/audit.log`).
   - More than `analysis.pre_commit.max_findings_before_block` `HIGH` findings → blocked.
   - Below `analysis.pre_commit.severity_threshold` → not even shown.
8. Prints a Rich-formatted report.
9. If there are warnings, interactive prompt: **[P]roceed / [E]dit/amend / [A]bort**.
10. On proceed, delegates to `git commit -m "..."`.
11. (If `docs.auto_generate_on_commit: true`) Runs the post-commit doc generator on what just changed. Can never block the commit — the commit has already happened.

**Flags:**

- `-m, --message <msg>` — the commit message (forwarded to `git commit`).
- `--force` — override a CRITICAL block. The override is logged to `.vcaias/audit.log`.
- `--skip-ai` — skip the AI pass entirely and delegate straight to `git commit`. Useful when offline or for speed. Static analysis is also skipped in this path; use `ai.enabled: false` in `.vcaias.yml` if you want static-only analysis.

**Performance:** the pipeline targets < 10 seconds for files up to 5,000 lines by sending diffs (not whole files), running static + AI in parallel, and caching by content hash.

---

## `vcaias merge`

```bash
vcaias merge <branch>                     # analyze, then execute the merge
vcaias merge <branch> --predict           # analysis only, no merge
```

Predicts what will happen when `<branch>` is merged into your current branch, before doing it.

**Three layers of conflict detection:**

1. **Textual conflicts** — pygit2's `merge_trees()` does a dry-run merge to find the same conflicts Git itself would find. No working-tree side effects.
2. **Structural conflicts** — for files with no textual conflict, parses both versions with tree-sitter to find functions modified on both sides (a structural risk Git will not catch).
3. **Semantic conflicts** — sends the dual diffs to the LLM and asks: "Do these changes conflict semantically?" (e.g., two devs changing the same function's intended behavior). Toggleable via `merge.semantic_analysis`.

**Output (`MergePrediction`):**

- Risk score: `LOW` / `MEDIUM` / `HIGH` / `CRITICAL`.
- Textual conflict list with file/line locations.
- Structural and semantic risks with explanations.
- Suggested resolution snippets where the LLM is confident.
- Branch divergence info — how many commits ahead/behind, oldest divergent commit, time since divergence.

**Flags:**

- `--predict` — analyze only, never execute the merge. Exit code is 0 for low/medium risk, 2 for high/critical.

**Behavior without `--predict`:**

- VCAIAS runs the analysis, prints the report.
- On `HIGH` or `CRITICAL` risk it prompts before delegating to `git merge`.
- On lower risk it delegates immediately.
- Any extra positional args are forwarded to `git merge`.

---

## `vcaias scan`

```bash
vcaias scan [--staged] [--full] [--force] [--skip-ai]
```

Standalone security scan. The same security pipeline that runs inside `vcaias commit`, but invocable on its own — useful for CI, audits, or one-off checks.

**Subsystems run, in order:**

1. **Bandit** — Python security rules (subprocess + JSON output).
2. **Semgrep** — OWASP rules + secret detection.
3. **Custom rules** — regex / tree-sitter patterns from `security.custom_rules` in `.vcaias.yml`.
4. **CVE checker** — parses `requirements.txt`, `pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`, queries [OSV.dev](https://osv.dev) asynchronously.
5. **License checker** — validates dependency licenses against `security.allowed_licenses`.
6. **AI augmentation** — the LLM reviews findings to filter false positives and suggest fixes (if `security.ai_augmentation: true` and `--skip-ai` is not set).

**Scope:**

- `--staged` — only scan files currently staged.
- `--full` — scan the entire working tree.
- With neither flag set, VCAIAS defaults to `--staged` if anything is staged, otherwise `--full`.

**Flags:**

- `--force` — override a blocking decision. Logged to `.vcaias/audit.log` as `FORCE_SCAN_OVERRIDE`.
- `--skip-ai` — skip the AI augmentation pass. Useful offline.

**Exit codes:**

- `0` — scan completed with no blocking findings (warnings are allowed).
- `1` — scan blocked on CRITICAL findings (exit non-zero makes this usable as a CI gate).

```bash
vcaias scan --full || exit 1
```

Note: the current release does not expose a `--format=json` flag. The report is always Rich-formatted for the terminal.

---

## `vcaias docs`

```bash
vcaias docs --generate                 # full project docs (e.g. README)
vcaias docs --update                   # update existing docs from recent commits
vcaias docs --scope <path>             # generate/update docs for one module/dir
```

AI-driven documentation generation. Two trigger modes:

### Auto-trigger (after `vcaias commit`)

If `docs.auto_generate_on_commit: true`, VCAIAS analyzes what was just committed:

- **New project detected** (no README, first commit) → drafts a full README.
- **New feature detected** (new modules / classes / public API) → drafts a feature page or section.
- **Existing-doc update needed** → patches existing docs rather than overwriting.

### Standalone

Run `vcaias docs --generate` (or `--update`, or `--scope <path>`) at any time. The flow is:

1. Tree-sitter extracts module structure and public API.
2. VCAIAS detects whether this is a new project, a new feature, or an update.
3. **Optional interactive Q&A** (max 3 questions by default, configurable via `docs.max_questions`). Each can be skipped with Enter.
4. The LLM generates docs in the configured `docs.output_format` (`markdown` by default).
5. A diff preview (for updates) or full preview (for new docs) is shown.
6. You choose: **[A]ccept and write / [E]dit in editor / [S]kip**.
7. Accepted docs are written to disk.
8. You are prompted to commit them (or, if `docs.auto_commit_docs: true`, they are committed automatically as `docs: auto-generated documentation for <name>`).

**Flags:**

- `--generate` — force "new doc" mode. Writes new files (README, feature page) without trying to patch.
- `--update` — force "update existing doc" mode. Patches a file that already exists.
- `--scope <path>` — restrict extraction to this subtree (e.g., `--scope src/auth`).

Docs are **post-commit, not pre-commit** — they never block your flow. You always review before anything is written.

Exit code is `0` as long as the run completes, regardless of whether you accepted the generated docs.

---

## `vcaias config`

```bash
vcaias config --show
vcaias config --get <key>
```

Inspect the merged configuration (project + user + defaults).

- `vcaias config --show` — prints the fully merged config as JSON.
- `vcaias config --get ai.primary_provider` — prints a single value, dotted path.

Editing happens by hand in `.vcaias.yml` (project) or `~/.config/vcaias/config.yml` / `%APPDATA%\vcaias\config.yml` (user). The in-CLI setter is not wired up in this release; the example file at `.vcaias.yml.example` is the fastest way to bootstrap a project config:

```bash
cp .vcaias.yml.example .vcaias.yml
```

For the full set of keys, see [configuration.md](configuration.md).

---

## Git passthrough

Anything VCAIAS does not recognize is forwarded directly to the system `git` binary. The wrapping is transparent: stdin, stdout, stderr, exit code, environment, and arguments are all preserved.

```bash
vcaias status
vcaias push origin main
vcaias log --oneline -20
vcaias rebase -i HEAD~5
vcaias stash pop
```

…all behave exactly like the corresponding `git` invocation. This means you can `alias git=vcaias` and your existing workflows keep working, with the AI commands available when you want them.

The recognized command list is fixed: `commit`, `merge`, `scan`, `docs`, `config`. Everything else passes through.
