"""Memory content hashing (AG-T062), mirroring
`app.domain.registry.schema_hash.hash_tool_schema`'s "digest, never the
payload" shape for arbitrary memory content (a plain string, not
necessarily JSON) - the digest recorded on every `MemoryProvenanceRecord`
so a later access can be checked against exactly what was written, without
ever persisting the raw content itself."""

from __future__ import annotations

import hashlib


def hash_memory_content(content: str) -> str:
    """Stable SHA-256 hex digest of one piece of memory content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


__all__ = ["hash_memory_content"]
