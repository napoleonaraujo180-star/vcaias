# `git/` — Git integration

VCAIAS uses [pygit2](https://www.pygit2.org/) (libgit2 bindings) for everything that needs programmatic Git access — staged file inspection, branch divergence, dry-run merges. For everything else, it shells out to the system `git` binary, which guarantees full compatibility with hooks, submodules, custom remotes, and anything else your local Git setup expects.

| File | Responsibility |
|---|---|
| `repository.py` | `VcaiasRepo` — the wrapper around `pygit2.Repository`. |
| `staging.py` | Extracts staged files and their diffs. |
| `branches.py` | Branch references, merge base, divergence analysis. |
| `merge_sim.py` | Dry-run merge simulation for textual conflict detection. |
| `passthrough.py` | Subprocess delegation to system `git`. |

## `VcaiasRepo`

The entry point for everything in `core/` that needs to talk to Git.

```python
from vcaias.git.repository import VcaiasRepo

repo = VcaiasRepo.discover()   # walks up from cwd looking for .git
repo = VcaiasRepo(path="/some/repo")
```

`discover()` is what the CLI uses. It raises `GitError` (from `utils.errors`) if no Git repo is found.

The wrapper exposes the underlying `pygit2.Repository` plus higher-level helpers used by the orchestrators — current branch, head commit, listing remotes, working tree path.

## Staged files

`staging.list_staged_files(repo)` returns a list of `StagedFile`:

| Field | Meaning |
|---|---|
| `path` | Repo-relative path. |
| `status` | `added`, `modified`, `deleted`, `renamed`. |
| `old_content` / `new_content` | Bytes from the index and the working tree. |
| `hunks` | List of `DiffHunk` (old/new line ranges + the actual diff text). |

Files larger than 512 KB are skipped (logged at info level). This avoids sending huge generated files to the LLM.

## Branches and divergence

`branches.compute_divergence(repo, head, target)` returns a `DivergenceInfo`:

| Field | Meaning |
|---|---|
| `merge_base` | The common ancestor commit. |
| `ahead` | Commits on `head` but not on `target`. |
| `behind` | Commits on `target` but not on `head`. |
| `oldest_divergent_commit` | The first commit where the branches separated. |
| `days_since_divergence` | Wall-clock days since `oldest_divergent_commit`. |

`MergePredictor` uses this to surface the "your branch is N days stale" warnings, governed by `merge.divergence_alert_days` in `.vcaias.yml`.

## Dry-run merges

`merge_sim.simulate_merge(repo, head, target)` returns a `MergeSimulation`:

| Field | Meaning |
|---|---|
| `textual_conflicts` | List of `TextualConflict` — file path, hunk, the three-way conflict markers. |
| `clean_files` | Files that merged cleanly. |
| `added_files` | Files added by either side. |
| `removed_files` | Files removed by either side. |

Internally this calls `pygit2.merge_trees()` against the merge base, head tree, and target tree. Crucially, **it does not touch the working directory** — the simulation is purely in-memory, so you can run it without disturbing whatever you're currently doing.

## Passthrough

`passthrough.passthrough(args)` is a thin wrapper around `subprocess.run(["git", *args])` that:

- Inherits stdin/stdout/stderr.
- Preserves exit code.
- Preserves the environment.
- Returns the exit code to the caller (so the CLI can use it as its own).

The CLI router (`cli/git_commands.py`) recognizes a fixed set of VCAIAS commands (`commit`, `merge`, `scan`, `docs`, `config`) and forwards everything else to passthrough. This is what makes `vcaias status`, `vcaias log`, `vcaias rebase`, etc. work transparently.

## Why pygit2 *and* subprocess?

- **pygit2** is in-process, doesn't require shelling out, and gives us programmatic control of merges without touching the working tree. We use it for everything that needs analysis.
- **subprocess** ensures full compatibility with the user's actual `git` install — including hooks, credential helpers, custom commands, GPG signing, submodules, and anything else they've configured. We use it for everything we don't want to reimplement.

This split is one of the architectural decisions called out in `IMPLEMENTATION_PLAN.md` and is core to VCAIAS's "drop-in replacement" promise.
