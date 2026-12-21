"""Tool capability fingerprinting (AG-T052).

`app.domain.registry.schema_hash.hash_tool_schema` (AG-T018) already
canonicalizes a tool's raw JSON *schema* alone into `schema_digest`, the
value persisted on `ToolRegistryEntry` at registration time. This task
asks for something broader: a fingerprint over schema *and* description
together, so a tool whose schema is untouched but whose description was
silently edited (a common "MCP rug pull" shape - the interface looks
identical but the model is now told to do something different) is still
caught as a capability change. Reusing `hash_tool_schema`'s exact digest
algorithm/signature is deliberately avoided here rather than changed in
place, since that digest is a shipped, tested part of AG-T018's
`POST /tools` contract - this module adds a second, richer fingerprint
alongside it instead of altering it.
"""

from __future__ import annotations

import hashlib
import json


def compute_tool_fingerprint(schema: dict[str, object], description: str | None) -> str:
    """A stable SHA-256 hex digest over `{"schema": schema, "description":
    description}`, canonicalized the same way `hash_tool_schema` is
    (`sort_keys=True`, no incidental whitespace) so two observations that
    differ only in key order or formatting never look like a capability
    change."""
    canonical = json.dumps(
        {"schema": schema, "description": description},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def has_capability_changed(previous_fingerprint: str | None, current_fingerprint: str) -> bool:
    """`True` only if there *is* a previous fingerprint and it differs from
    the current one. A tool observed for the first time (`previous_fingerprint
    is None`) has nothing to compare against yet, so it is never reported
    as "changed" - there is no baseline for a first observation to drift
    from."""
    if previous_fingerprint is None:
        return False
    return previous_fingerprint != current_fingerprint


__all__ = ["compute_tool_fingerprint", "has_capability_changed"]
