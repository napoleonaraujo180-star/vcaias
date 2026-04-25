# `cache/` — analysis cache

VCAIAS caches the results of every analysis run. If you commit a file, then commit the same file again with no changes, the second commit gets the cached result instantly instead of re-running tree-sitter, Bandit, and the LLM.

| File | Responsibility |
|---|---|
| `store.py` | `CacheStore` — the SQLite backend. |
| `analysis_cache.py` | `AnalysisCache` — content-hash + config-hash keyed lookups with TTL. |

## Where the cache lives

In your repo at `<repo_root>/.vcaias/cache.db`. It's created lazily on first use and is safe to delete at any time — VCAIAS will rebuild it.

You almost certainly want to add `.vcaias/` to your `.gitignore`:

```gitignore
.vcaias/
```

(The example `.vcaias.yml` does not need to be ignored — only the `.vcaias/` directory of generated artifacts does.)

## Cache key

Each entry is keyed on `SHA-256(file_content + serialized_config)`. The config is hashed in too, because changing your `.vcaias.yml` (e.g., adding a custom rule) should invalidate prior results.

This means:

- Editing a file → cache miss for that file (its hash changed).
- Editing `.vcaias.yml` → cache miss for every file (the config hash changed).
- Pulling someone else's commit that you've already analyzed → cache hit (their content matches yours).

## TTL

Entries expire after `analysis.cache.ttl_hours` (default 24). Expired entries are cleaned up lazily on read.

To disable caching entirely:

```yaml
analysis:
  cache:
    enabled: false
```

To extend the TTL — useful in CI where the same artifacts are analyzed many times:

```yaml
analysis:
  cache:
    ttl_hours: 168    # 1 week
```

## Implementation notes

- The SQLite database is opened in WAL (Write-Ahead Logging) mode so concurrent VCAIAS invocations don't block each other.
- `CacheStore` exposes `get(key)`, `put(key, value, ttl)`, `invalidate(key)`, and `clear()`.
- `AnalysisCache` wraps `CacheStore` with the hashing logic — callers pass file content + config and get back an `AnalysisReport` (or `None`).

## Programmatic clearing

If you need to wipe the cache from a script:

```python
from vcaias.cache.store import CacheStore

CacheStore.discover().clear()
```

…or just delete the directory:

```bash
rm -rf .vcaias/cache.db
```
