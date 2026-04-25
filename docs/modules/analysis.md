# `analysis/` — static analysis engines

This module is everything VCAIAS does *without* an LLM: AST parsing, language detection, security scanners, dependency vulnerability checks, and license validation. The orchestrators in `core/` wire these into the pipelines.

| File | Responsibility |
|---|---|
| `tree_sitter_parser.py` | AST parsing and function extraction via tree-sitter. |
| `language_support.py` | Maps file extensions to languages and grammars. 8 built-in languages. |
| `bandit_runner.py` | Bandit subprocess runner (Python security). |
| `semgrep_runner.py` | Semgrep subprocess runner (OWASP + secrets). |
| `rules_engine.py` | Custom regex/pattern rules from `.vcaias.yml`. |
| `cve_checker.py` | OSV.dev async API queries against dependency manifests. |
| `license_checker.py` | Dependency license compliance. |

## Tree-sitter parsing

`TreeSitterParser` provides:

- `parse(source, language)` → `ParseResult` with the AST root and a list of `FunctionNode`s (name, line range, parameter list).
- Used by `core/diff_analyzer.py` to figure out which functions a diff actually touched.
- Used by `core/merge_predictor.py` for the structural-conflict layer.
- Used by `core/doc_generator.py` to extract module structure.

If a tree-sitter grammar isn't available for a language, the parser logs a warning and returns an empty result. The pipeline degrades gracefully — files in unsupported languages are still committed, just with shallower analysis.

## Languages

`LanguageRegistry` (the singleton `default_registry`) ships with eight languages:

| Language | Extensions |
|---|---|
| Python | `.py`, `.pyi` |
| JavaScript | `.js`, `.mjs`, `.cjs` |
| TypeScript | `.ts`, `.tsx` |
| Java | `.java` |
| Go | `.go` |
| Rust | `.rs` |
| C | `.c`, `.h` |
| C++ | `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh` |

You can add languages via a `LanguagePlugin` — see [plugin-development.md](../plugin-development.md). The plugin declares its file extensions and provides the tree-sitter grammar.

## Bandit (Python only)

`run_bandit(file_path, content)` writes the staged content to a temp file, runs `bandit --format json`, and parses the result into `Finding`s. Used by both the pre-commit pipeline and `vcaias scan`.

The mapping from Bandit severity (LOW/MEDIUM/HIGH) to VCAIAS severity (`low`/`medium`/`high`) is direct.

## Semgrep

`run_semgrep(file_paths, rulesets)` shells out to `semgrep --json` with the configured rulesets (defaults to `p/owasp-top-ten` and `p/secrets`). Returns `Finding`s.

If `semgrep` isn't on PATH, this scanner is silently skipped. Bandit and the custom rules engine still run.

## Custom rules

`rules_engine.evaluate_rules(rules, file_path, content)` applies user-defined regex patterns from `security.custom_rules` (see [configuration.md](../configuration.md#custom-rules)). Each rule produces zero or more `Finding`s.

Example use case: ban hardcoded internal tokens, detect deprecated APIs, flag references to a deleted module. Anything you can express as a regex.

## CVE checker

`scan_project_manifests(repo_root)` is async and:

1. Looks for known dependency manifests at the repo root: `requirements.txt`, `pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`.
2. Parses each into `(name, version, ecosystem)` tuples.
3. Batches the tuples and queries the [OSV.dev](https://osv.dev) API via `httpx`.
4. Each vulnerability returned becomes a `Finding` with category `dependency`, severity derived from CVSS, and a CWE ID where available.

OSV is queried with a per-batch timeout (configurable; the default is conservative). Failures don't crash the scan — they log a warning.

## License checker

For each parsed dependency, the license checker:

1. Reads the declared license (from manifest metadata or via `pip show` / `npm view`-style lookup).
2. Compares against `security.allowed_licenses`.
3. Produces a `Finding` for anything outside the allowlist (severity `high` for copyleft, `medium` otherwise).

The default allowlist is `[MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC]`. Tighten or loosen it per project.

## Performance notes

- Tree-sitter parsing is fast (sub-millisecond for small files).
- Bandit and Semgrep are subprocess calls — they dominate static-analysis time on Python files. Both are run in parallel with the AI pass.
- The CVE check is async and only re-queries when manifests change (cached by content hash).
- All static analysis results enter the same SQLite cache as AI results, keyed by content hash.

## Disabling specific scanners

The whole security pipeline:

```yaml
security:
  enabled: false
```

Just the CVE check (e.g., for offline environments):

```yaml
security:
  cve_check: false
```

Just the license check:

```yaml
security:
  license_check: false
```

Just the AI augmentation pass on top of the static results:

```yaml
security:
  ai_augmentation: false
```
