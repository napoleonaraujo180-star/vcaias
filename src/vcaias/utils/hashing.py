"""Content hashing utilities for cache keys."""

import hashlib


def content_hash(data: bytes) -> str:
    """Return a SHA-256 hex digest of the given bytes."""
    return hashlib.sha256(data).hexdigest()


def file_hash(path: str) -> str:
    """Return a SHA-256 hex digest of a file's contents."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
