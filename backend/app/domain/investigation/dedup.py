"""Finding deduplication digest (AG-T073).

Same "digest, never payload" discipline `mcp_trust.compute_tool_fingerprint`
(AG-T052), `tool_authorization.canonicalize_arguments` (AG-T055) and
`memory_security.hash_memory_content` (AG-T062) already established, reused
a 5th time here for a different purpose: recognizing "this is the same
underlying condition already being tracked" rather than hashing anything
secret. Two findings dedup to the same key only if they share every field
that defines *what* was detected (category, rule version, session, and a
category-specific detail digest) - the detector's confidence/severity and
timing are deliberately excluded, since a re-detection with a slightly
different confidence score is still the same finding, not a new one.
"""

from __future__ import annotations

import hashlib


def compute_finding_dedup_key(
    *,
    category: str,
    rule_version: str,
    session_id: str | None,
    correlation_id: str | None,
    detail_digest: str,
) -> str:
    """A stable digest identifying "this finding" for dedup purposes.
    `detail_digest` is caller-supplied - typically a digest the detecting
    module already computed (an arguments digest, a content hash, a rule
    id) - so this function never needs to know the shape of any specific
    module's evidence."""
    canonical = "|".join(
        [
            category,
            rule_version,
            session_id or "",
            correlation_id or "",
            detail_digest,
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


__all__ = ["compute_finding_dedup_key"]
