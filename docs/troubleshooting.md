# Troubleshooting

Common problems people hit when setting up or running VCAIAS, and how to resolve each one.

If you do not see your issue here, run VCAIAS with the verbose flag and include the output in your bug report:

```bash
vcaias --verbose commit -m "…"
```

---

## Install and startup

### `vcaias: command not found`

The `vcaias` script is installed but not on `PATH`.

- If you used **pipx**: run `pipx ensurepath` and open a new terminal.
- If you used **pip** in a virtualenv: the venv must be activated. `which vcaias` (or `where vcaias` on Windows) tells you where the shim lives.
- If you used **pip --user**: add `~/.local/bin` (Unix) or `%APPDATA%\Python\Python3XX\Scripts` (Windows) to `PATH`.

Verify with:

```bash
vcaias --version
```

### `ModuleNotFoundError: No module named 'anthropic'` (or `openai`, `ollama`, `tree_sitter`, `bandit`)

You installed core VCAIAS without the optional extras. Reinstall with the relevant one:

```bash
pip install "vcaias[all]"       # everything
pip install "vcaias[ai]"        # anthropic + openai + ollama clients
pip install "vcaias[analysis]"  # tree-sitter + bandit
```

### `pygit2` fails to install on Windows

`pygit2` ships prebuilt wheels for all supported Python versions. If pip tries to build from source you are either on an unsupported Python (< 3.11), or you picked a pre-release wheel. Pin to a supported Python and try again.

### `pip install -e ".[dev]"` fails in the repo

Make sure you have Python 3.11 or newer (`python --version`). VCAIAS uses match statements and PEP 604 syntax that earlier versions do not accept.

---

## Running `vcaias commit`

### "No staged changes"

VCAIAS only analyzes what `git add` has staged. Unstaged changes are invisible to it. Stage first:

```bash
git add src/changed_file.py
vcaias commit -m "…"
```

### Commit hangs for several seconds, then fails with a timeout

Your AI provider is unreachable. VCAIAS tries each provider for `ai.timeout_seconds` (default 8 s) before falling back. You can:

- Check connectivity to the provider you set as primary.
- Reorder `ai.fallback_order` so a faster provider is first.
- Run `vcaias commit --skip-ai` to skip the AI pass entirely.
- Set `ai.enabled: false` in `.vcaias.yml` to disable AI permanently.

A network failure does not prevent the commit on its own — VCAIAS proceeds with static-only analysis when every provider fails.

### "Commit aborted due to blocking findings. Use --force to override."

A `CRITICAL` finding was raised (or more than `analysis.pre_commit.max_findings_before_block` `HIGH` ones). Options:

1. **Fix the finding.** This is almost always the right answer.
2. **Override it** with `vcaias commit --force`. The override is logged to `.vcaias/audit.log` with a timestamp, action, and the finding IDs. Use this when you know the finding is a false positive and you want a record.
3. **Tighten or loosen thresholds** in `.vcaias.yml` if the defaults are wrong for your project:

   ```yaml
   analysis:
     pre_commit:
       severity_threshold: high            # only show HIGH and CRITICAL
       max_findings_before_block: 5
   ```

### "AI returned empty / malformed output"

Sometimes providers return content that does not parse as JSON. VCAIAS falls back to a regex extractor, but if that also fails you will see this warning and the AI pass is silently skipped for this run.

If it happens consistently:

- Make sure `ai.providers.<name>.model` is a recent, instruction-tuned model. Small or older models often ignore the JSON-only instruction.
- Increase `ai.timeout_seconds` if the model is slow and is being cut off mid-response.
- Enable `--verbose` to see the raw response in the log.

### Pre-commit takes too long

The performance target is under 10 seconds per file up to 5,000 lines, but you can optimize further:

- **Cache is not helping?** Check `.vcaias/cache.db` exists and is readable. Check `analysis.cache.enabled` is `true`. A cache miss on every run usually means the config hash is changing — e.g., if a plugin injects volatile data into the config.
- **Too many staged files?** Break the commit into smaller chunks. Each file is cached independently, so a large first commit amortizes over subsequent ones.
- **Semgrep is slow.** Semgrep does a lot. If you do not need it, make sure it is not on your `PATH` — VCAIAS silently skips it when absent. Bandit and the custom rules engine will still run.

---

## Running `vcaias merge`

### "Branch not found: <name>"

VCAIAS looks up the branch by its local reference (`refs/heads/<name>`). If you only have a remote-tracking branch, fetch it first:

```bash
git fetch origin
vcaias merge --predict origin/feature-x    # remote ref syntax works
```

### Merge prediction takes a long time

The semantic layer sends dual diffs to the LLM. On large branches it dominates the runtime. Disable it for quick checks:

```yaml
merge:
  semantic_analysis: false
```

The textual and structural layers still run.

### "pygit2 merge_trees raised" / libgit2 error

Usually means your repo is in an unusual state — detached HEAD, mid-rebase, or the target branch points at a commit that no longer exists. Finish or abort the in-progress operation:

```bash
git status              # figure out what's going on
git rebase --abort      # if mid-rebase
git merge --abort       # if mid-merge
```

…and try again.

---

## Running `vcaias scan`

### "semgrep not found" in verbose output

Semgrep is not installed. Either:

```bash
pip install semgrep
```

…or ignore it — VCAIAS silently skips Semgrep when it is absent. Bandit, the custom rules engine, the CVE checker, and the license checker all continue to run.

### OSV.dev CVE check returns no results for known-vulnerable dependencies

- Your network is blocking `https://api.osv.dev/`. Check with `curl -v https://api.osv.dev/`.
- Your manifest is in a non-standard location. VCAIAS looks at the repo root for `requirements.txt`, `pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`. Non-root manifests are not scanned.
- The CVE check is disabled: `security.cve_check: false`.

### License check blocks everything you use

Your allowlist is too tight. The default is conservative:

```yaml
security:
  allowed_licenses: [MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC]
```

Add the licenses your dependencies use:

```yaml
security:
  allowed_licenses: [MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, MPL-2.0, LGPL-3.0]
```

Or disable the check entirely:

```yaml
security:
  license_check: false
```

---

## Running `vcaias docs`

### "Documentation generation skipped (AI unavailable or disabled)"

The doc generator needs AI. Static analysis alone cannot write prose. Set at least one provider's API key, or configure Ollama as the primary provider.

### The generated docs keep overwriting my README instead of patching it

The generator patches existing docs; it does not overwrite them unless it decides the existing doc is wholly wrong. If you want to force "update-only" behavior:

```bash
vcaias docs --update
```

### The Q&A asks too many questions

Lower the cap:

```yaml
docs:
  max_questions: 1
```

Or disable the questions entirely:

```yaml
docs:
  ask_context_questions: false
```

### I accidentally accepted bad docs — how do I revert?

If auto-commit is off (the default), the docs are only on disk: `git checkout -- <path>` reverts. If auto-commit is on: `git revert <commit>` is safe; the auto-commit message always starts with `docs:` so it is easy to spot in `git log`.

---

## Configuration

### "ConfigError: field <x> is invalid"

The schema is validated with Pydantic. The error includes the dotted path to the offending key. Common causes:

- Typo in a key name. Compare against [configuration.md](configuration.md).
- Wrong type — e.g., `severity_threshold: 3` when it should be `severity_threshold: medium`.
- Unknown enum value — `severity_threshold: warn` is not one of `info / low / medium / high / critical`.

### `vcaias config --show` prints unexpected values

You probably have a user config at `~/.config/vcaias/config.yml` (Unix) or `%APPDATA%\vcaias\config.yml` (Windows) that is overriding defaults you forgot about. Open the file and check.

Merge precedence is project > user > defaults.

### Changing `.vcaias.yml` has no effect

The cache is config-hashed, so config changes invalidate the cache automatically. If that is not happening:

- Check the file is at the repo root or a parent of it. VCAIAS walks up from the cwd looking for the first `.vcaias.yml`.
- Check the file is valid YAML (`vcaias config --show` will fail on invalid YAML).
- Make sure you are editing the file you think you are. `vcaias --verbose config --show` logs the path it loaded from.

---

## Cache

### "Database is locked"

Two VCAIAS processes tried to write the cache at the same time. WAL mode avoids this in almost all cases, but heavy CI parallelism can still trigger it. Either serialize the runs, or disable the cache in CI:

```yaml
analysis:
  cache:
    enabled: false
```

### The cache grew huge

Delete it:

```bash
rm -rf .vcaias/cache.db
```

VCAIAS rebuilds on the next run. You can also lower the TTL:

```yaml
analysis:
  cache:
    ttl_hours: 12
```

### I want to test "what would happen with a cold cache"

```bash
rm -rf .vcaias/cache.db
vcaias commit -m "…"
```

Cache files are local to a clone; deleting them has no effect on anyone else.

---

## Plugins

### A plugin I installed is not loading

VCAIAS discovers plugins via entry points under the `vcaias.plugins` group. Verify:

```python
from vcaias.plugins.loader import discover_plugins
for ep, cls in discover_plugins():
    print(ep.name, cls)
```

If your plugin is not listed, its `pyproject.toml` is not exposing the entry point correctly. Double-check:

```toml
[project.entry-points."vcaias.plugins"]
my-plugin = "my_package:MyPlugin"
```

…then reinstall the plugin package (`pip install -e .` for local development).

Also check that plugin loading is not disabled in your config:

```yaml
plugins:
  enabled: true
```

### A plugin keeps raising and cluttering logs

Plugin exceptions are caught by the host, but they still log a warning. To silence a specific plugin without uninstalling:

```yaml
plugins:
  enabled: false
```

…which disables all of them. Selective disabling is not yet supported.

---

## Git integration

### "Not a git repository (or any parent up to mount point …)"

`vcaias` must be run inside a Git work tree. Run `git init` first if this is a new project.

### Passthrough commands behave differently than `git`

They should not. `vcaias status` is literally `subprocess.run(["git", "status"])`. If something is different, check:

- Environment — some shells customize `git` via aliases; VCAIAS does not invoke aliases by default.
- `PATH` — VCAIAS uses the first `git` on your `PATH`. If you have more than one install, `which git` tells you which one it is using.

File a bug if the difference persists.

### Pre-commit hook conflicts with `vcaias commit`

VCAIAS does not install Git hooks by itself. If you have your own `.git/hooks/pre-commit` from `pre-commit` (the framework) or similar, it runs *during* `git commit` — i.e., *after* VCAIAS's own pipeline, inside the delegated subprocess. This is the intended interaction; both layers get to veto the commit.

---

## Getting more help

- Open a bug on GitHub with the verbose log (`vcaias --verbose <command>`), your OS, your Python version, and the output of `vcaias config --show`.
- For security issues, follow [SECURITY.md](../SECURITY.md).
- For contribution questions, see [CONTRIBUTING.md](../CONTRIBUTING.md).
