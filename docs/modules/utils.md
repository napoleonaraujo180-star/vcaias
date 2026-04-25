# `utils/` — shared utilities

Small helpers used across the codebase. Documented here so plugin authors and contributors know what's available before reinventing it.

| File | Responsibility |
|---|---|
| `errors.py` | The `VcaiasError` exception hierarchy. |
| `hashing.py` | Content-addressable SHA-256 helpers. |
| `timing.py` | Timing decorators and context managers. |
| `logging.py` | Structured logging setup. |

## `errors.py`

All VCAIAS-raised exceptions inherit from `VcaiasError`. Catch the base class to handle "anything VCAIAS-related":

```
VcaiasError
├── GitError              raised by git/ when libgit2 or git fails
├── AIProviderError       raised by ai/providers when an LLM call fails
├── ConfigError           raised by config/ on invalid YAML or schema violation
├── AnalysisError         raised by analysis/ when a scanner errors
├── PluginError           raised by plugins/ when a plugin misbehaves
└── SecurityBlockError    raised when a CRITICAL security finding blocks a commit
```

If you're writing a plugin or extending VCAIAS, raise the most specific subclass that fits. The CLI translates these into clean, color-coded error messages instead of stack traces.

## `hashing.py`

Used by `cache/` for content-addressable cache keys.

```python
from vcaias.utils.hashing import hash_content, hash_combined

key = hash_content(file_bytes)                   # SHA-256 of bytes
key = hash_combined(file_bytes, config_dict)     # SHA-256 of file + serialized config
```

Stable across platforms and Python versions — the cache database is portable.

## `timing.py`

Use these for the timing numbers VCAIAS prints in its reports.

As a context manager:

```python
from vcaias.utils.timing import measure

with measure() as t:
    do_work()
print(f"took {t.elapsed_ms} ms")
```

As a decorator:

```python
from vcaias.utils.timing import timed

@timed
async def run_static_analysis(file): ...
# logs "run_static_analysis: 132ms" at debug level
```

## `logging.py`

`setup_logging(level="info", structured=False)` configures the root logger. The CLI calls this once at startup based on `--verbose` / `--quiet` flags.

Inside any module:

```python
from vcaias.utils.logging import get_logger

log = get_logger(__name__)
log.info("…")
log.warning("…")
log.error("…", exc_info=True)
```

`get_logger` returns a child logger namespaced by the module path, so users can filter (e.g., `LOG_LEVEL_VCAIAS_AI=debug`) per area.
