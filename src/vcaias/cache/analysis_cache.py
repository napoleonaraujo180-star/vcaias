"""High-level analysis cache interface using content-hash keys."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from vcaias.cache.store import CacheStore
from vcaias.core.findings import Finding
from vcaias.utils.hashing import content_hash
from vcaias.utils.logging import get_logger

logger = get_logger("cache.analysis")

CACHE_DIR_NAME = ".vcaias"
CACHE_DB_NAME = "cache.db"


class AnalysisCache:
    """High-level cache for analysis findings, keyed by file content hash."""

    def __init__(
        self,
        repo_workdir: Path,
        ttl_hours: int = 24,
        enabled: bool = True,
    ) -> None:
        self._enabled = enabled
        self._ttl_seconds = ttl_hours * 3600
        self._store: CacheStore | None = None

        if enabled:
            cache_dir = repo_workdir / CACHE_DIR_NAME
            self._store = CacheStore(cache_dir / CACHE_DB_NAME)

    @property
    def enabled(self) -> bool:
        return self._enabled and self._store is not None

    @staticmethod
    def config_hash(config_dict: dict) -> str:
        """Produce a stable hash of the analysis-relevant config."""
        # Only hash config sections that affect analysis output
        relevant_keys = ["ai", "analysis", "security"]
        filtered = {k: config_dict.get(k) for k in relevant_keys if k in config_dict}
        blob = json.dumps(filtered, sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()[:16]

    @staticmethod
    def _make_cache_key(file_path: str, content_hash_val: str, cfg_hash: str) -> str:
        """Compose a cache key from file path + content hash + config hash."""
        combined = f"{file_path}|{content_hash_val}|{cfg_hash}"
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()

    def get(
        self,
        file_path: str,
        file_content: bytes,
        config_dict: dict,
    ) -> list[Finding] | None:
        """Retrieve cached findings for a file. Returns None if cache miss."""
        if not self.enabled or self._store is None:
            return None

        c_hash = content_hash(file_content)
        cfg_hash = self.config_hash(config_dict)
        key = self._make_cache_key(file_path, c_hash, cfg_hash)

        cached = self._store.get(key)
        if cached is None:
            return None

        try:
            return [Finding.model_validate(f) for f in cached]
        except Exception as e:
            logger.warning("Failed to deserialize cached findings: %s", e)
            return None

    def put(
        self,
        file_path: str,
        file_content: bytes,
        config_dict: dict,
        findings: list[Finding],
    ) -> None:
        """Store findings in the cache."""
        if not self.enabled or self._store is None:
            return

        c_hash = content_hash(file_content)
        cfg_hash = self.config_hash(config_dict)
        key = self._make_cache_key(file_path, c_hash, cfg_hash)

        serialized = [f.model_dump() for f in findings]
        try:
            self._store.put(
                cache_key=key,
                file_path=file_path,
                content_hash=c_hash,
                config_hash=cfg_hash,
                findings=serialized,
                ttl_seconds=self._ttl_seconds,
            )
        except Exception as e:
            logger.warning("Failed to cache findings: %s", e)

    def clear(self) -> None:
        """Clear all cache entries."""
        if self._store is not None:
            self._store.clear()

    def prune_expired(self) -> int:
        """Remove expired entries."""
        if self._store is None:
            return 0
        return self._store.prune_expired()
