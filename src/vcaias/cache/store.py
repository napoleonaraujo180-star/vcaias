"""SQLite-backed cache store for VCAIAS analysis results.

The cache lives at `<repo>/.vcaias/cache.db` and is keyed by the SHA-256
hash of (file_content + config_hash). Entries have TTL-based expiration.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from vcaias.utils.logging import get_logger

logger = get_logger("cache.store")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_cache (
    cache_key TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    findings_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_expires_at ON analysis_cache(expires_at);
CREATE INDEX IF NOT EXISTS idx_file_path ON analysis_cache(file_path);
"""


class CacheStore:
    """SQLite cache store with TTL-based expiration."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def get(self, cache_key: str) -> list[dict] | None:
        """Retrieve cached findings by key. Returns None if missing or expired."""
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT findings_json, expires_at FROM analysis_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()

        if row is None:
            return None

        findings_json, expires_at = row
        if expires_at <= now:
            logger.debug("Cache entry expired: %s", cache_key[:12])
            self.delete(cache_key)
            return None

        try:
            return json.loads(findings_json)
        except json.JSONDecodeError:
            logger.warning("Corrupted cache entry: %s", cache_key[:12])
            self.delete(cache_key)
            return None

    def put(
        self,
        cache_key: str,
        file_path: str,
        content_hash: str,
        config_hash: str,
        findings: list[dict],
        ttl_seconds: int = 86400,
    ) -> None:
        """Store findings in the cache with a TTL."""
        now = time.time()
        expires_at = now + ttl_seconds
        findings_json = json.dumps(findings)

        with self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO analysis_cache
                (cache_key, file_path, content_hash, config_hash, findings_json, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (cache_key, file_path, content_hash, config_hash, findings_json, now, expires_at),
            )

    def delete(self, cache_key: str) -> None:
        """Delete a specific cache entry."""
        with self._connect() as conn:
            conn.execute("DELETE FROM analysis_cache WHERE cache_key = ?", (cache_key,))

    def clear(self) -> None:
        """Clear all cache entries."""
        with self._connect() as conn:
            conn.execute("DELETE FROM analysis_cache")

    def prune_expired(self) -> int:
        """Remove expired entries. Returns the number of entries removed."""
        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM analysis_cache WHERE expires_at <= ?", (now,))
            return cursor.rowcount

    def stats(self) -> dict:
        """Return cache statistics."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM analysis_cache").fetchone()[0]
            expired = conn.execute(
                "SELECT COUNT(*) FROM analysis_cache WHERE expires_at <= ?",
                (time.time(),),
            ).fetchone()[0]
        return {"total_entries": total, "expired_entries": expired}
