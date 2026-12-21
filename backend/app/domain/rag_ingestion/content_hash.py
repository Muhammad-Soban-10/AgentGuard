"""Content hashing for RAG ingestion provenance (AG-T041).

Mirrors `app.domain.registry.schema_hash.hash_tool_schema`'s shape - one
small, deterministic hashing function used consistently at every point
content is hashed, so an ingestion path and a later integrity check
("has this chunk's content changed since it was ingested?") always hash
the same bytes the same way.
"""

from __future__ import annotations

import hashlib


def hash_content(content: str) -> str:
    """Compute a stable SHA-256 hex digest of a piece of ingested content
    (a whole document or one chunk), encoded as UTF-8. Used as the
    provenance record's/chunk's `content_hash` - the tamper-evidence
    primitive AG-T041's "hash ... metadata for ingestion" calls for."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


__all__ = ["hash_content"]
