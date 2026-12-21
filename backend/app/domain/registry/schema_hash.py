"""Tool schema hashing (AG-T018).

`ToolRegistryEntry` deliberately persists only a `schema_digest`, never the
raw tool schema (AG-T018's evidence: "Persist tool name, schema digest,
capability tags..." - digest, not the schema itself, keeping the registry
row small and avoiding storing potentially large/sensitive schema content
that belongs with the connector, not the governance record). This module is
the single place that digest is computed, so a registration path and a
later drift-detection check (comparing a live tool's current schema against
its registered digest) always hash the same way.
"""

from __future__ import annotations

import hashlib
import json


def hash_tool_schema(schema: dict[str, object]) -> str:
    """Compute a stable SHA-256 hex digest of a tool's JSON schema.

    Canonicalized via `json.dumps(..., sort_keys=True, separators=(",", ":"))`
    so semantically identical schemas hash identically regardless of key
    order or incidental whitespace - two schemas that differ only in key
    order must never be treated as a schema change.
    """
    canonical = json.dumps(schema, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


__all__ = ["hash_tool_schema"]
