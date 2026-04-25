"""Tests for the analysis cache + underlying SQLite store."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from vcaias.cache.analysis_cache import AnalysisCache
from vcaias.cache.store import CacheStore
from vcaias.core.findings import Finding, FindingCategory, Severity


def _sample_finding(file_path: str = "a.py") -> Finding:
    return Finding(
        category=FindingCategory.BUG,
        severity=Severity.MEDIUM,
        title="sample",
        description="x" * 60,
        file_path=file_path,
        line_start=12,
        confidence=0.7,
        source="ai:mock",
    )


class TestCacheStore:
    def test_put_and_get(self, tmp_path: Path) -> None:
        store = CacheStore(tmp_path / "cache.db")
        store.put(
            cache_key="k1",
            file_path="a.py",
            content_hash="h1",
            config_hash="c1",
            findings=[{"x": 1}],
            ttl_seconds=60,
        )
        got = store.get("k1")
        assert got == [{"x": 1}]

    def test_miss_returns_none(self, tmp_path: Path) -> None:
        store = CacheStore(tmp_path / "cache.db")
        assert store.get("does-not-exist") is None

    def test_expired_entry_returns_none(self, tmp_path: Path) -> None:
        store = CacheStore(tmp_path / "cache.db")
        store.put(
            cache_key="k_expired",
            file_path="a.py",
            content_hash="h",
            config_hash="c",
            findings=[{"x": 1}],
            ttl_seconds=-1,  # already expired
        )
        assert store.get("k_expired") is None

    def test_delete(self, tmp_path: Path) -> None:
        store = CacheStore(tmp_path / "cache.db")
        store.put("k1", "a.py", "h", "c", [{"x": 1}], ttl_seconds=60)
        store.delete("k1")
        assert store.get("k1") is None

    def test_clear(self, tmp_path: Path) -> None:
        store = CacheStore(tmp_path / "cache.db")
        store.put("k1", "a.py", "h", "c", [{"x": 1}], ttl_seconds=60)
        store.put("k2", "b.py", "h", "c", [{"x": 2}], ttl_seconds=60)
        store.clear()
        assert store.stats()["total_entries"] == 0

    def test_prune_expired(self, tmp_path: Path) -> None:
        store = CacheStore(tmp_path / "cache.db")
        store.put("k1", "a.py", "h", "c", [{"x": 1}], ttl_seconds=60)
        store.put("k2", "b.py", "h", "c", [{"x": 2}], ttl_seconds=-1)
        removed = store.prune_expired()
        assert removed == 1
        assert store.stats()["total_entries"] == 1


class TestAnalysisCache:
    def test_disabled_cache_returns_none(self, tmp_path: Path) -> None:
        cache = AnalysisCache(repo_workdir=tmp_path, enabled=False)
        assert cache.enabled is False
        assert cache.get("a.py", b"content", {}) is None

    def test_put_then_get_roundtrip(self, tmp_path: Path) -> None:
        cache = AnalysisCache(repo_workdir=tmp_path, ttl_hours=1)
        finding = _sample_finding()
        cache.put("a.py", b"content", {}, [finding])
        got = cache.get("a.py", b"content", {})
        assert got is not None
        assert len(got) == 1
        assert got[0].title == finding.title
        assert got[0].file_path == "a.py"

    def test_changed_content_is_cache_miss(self, tmp_path: Path) -> None:
        cache = AnalysisCache(repo_workdir=tmp_path)
        cache.put("a.py", b"v1", {}, [_sample_finding()])
        assert cache.get("a.py", b"v2", {}) is None

    def test_changed_config_is_cache_miss(self, tmp_path: Path) -> None:
        cache = AnalysisCache(repo_workdir=tmp_path)
        cache.put("a.py", b"v1", {"ai": {"primary_provider": "anthropic"}}, [_sample_finding()])
        # Same content, different AI config -> different hash -> miss
        assert cache.get("a.py", b"v1", {"ai": {"primary_provider": "openai"}}) is None

    def test_irrelevant_config_keys_do_not_affect_hash(self, tmp_path: Path) -> None:
        cache = AnalysisCache(repo_workdir=tmp_path)
        cache.put("a.py", b"v1", {"ai": {"enabled": True}}, [_sample_finding()])
        # Keys outside ai/analysis/security shouldn't affect the hash
        got = cache.get("a.py", b"v1", {"ai": {"enabled": True}, "unrelated": 42})
        assert got is not None

    def test_config_hash_stable(self) -> None:
        a = AnalysisCache.config_hash({"ai": {"x": 1}})
        b = AnalysisCache.config_hash({"ai": {"x": 1}})
        assert a == b

    def test_clear(self, tmp_path: Path) -> None:
        cache = AnalysisCache(repo_workdir=tmp_path)
        cache.put("a.py", b"v1", {}, [_sample_finding()])
        cache.clear()
        assert cache.get("a.py", b"v1", {}) is None
