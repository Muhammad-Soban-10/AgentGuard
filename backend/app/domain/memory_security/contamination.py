"""Memory write contamination rules (AG-T063).

A pure, no-DB verdict function - the same "decision logic never touches a
session/database" shape `app.domain.agent_sessions.revocation` and
`app.domain.tool_authorization.policy_engine` already established. Two
independent, versioned signals, kept small enough to stay in-code rather
than externalized to a JSON rule file (the same judgment call
`app.domain.tool_authorization.classification`'s impact-keyword frozenset
already made for a small, fixed rule set):

- **Untrusted, unsigned source.** A write whose source content carries a
  `TrustState` of `untrusted` or `provisional` (AG-T037's injection
  detection and AG-T041's provenance model both already use this same
  enum for "how much do we trust where this came from") and has no
  signature is exactly the shape of a poisoned-document or
  malicious-tool-output write landing in memory.
- **Conflicting provenance.** A write whose purpose/source contradicts an
  already-recorded provenance fact for the same compartment (the caller
  determines "conflicts" - e.g. a different agent silently overwriting
  another agent's still-valid entry under a different stated purpose) is
  flagged even when the write's own source is nominally trusted, since a
  conflict is itself the suspicious signal.

Either signal alone is enough to quarantine; this module never
de-escalates a flag once raised, the same escalation-only philosophy
`app.domain.tool_authorization.policy_engine` documents for its own
baseline table."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.registry.enums import TrustState

CONTAMINATION_RULESET_VERSION = "1"

_UNTRUSTED_SOURCE_STATES = frozenset({TrustState.UNTRUSTED, TrustState.PROVISIONAL})


class MemoryContaminationVerdict(BaseModel):
    """The result of evaluating one memory write against AG-T063's
    contamination rules."""

    model_config = ConfigDict(extra="forbid")

    ruleset_version: str
    quarantined: bool
    reason_codes: list[str] = Field(default_factory=list, max_length=20)


def evaluate_memory_write_contamination(
    *,
    source_trust_state: TrustState,
    has_signature: bool,
    conflicts_with_prior_provenance: bool,
) -> MemoryContaminationVerdict:
    reason_codes: list[str] = []
    if source_trust_state in _UNTRUSTED_SOURCE_STATES and not has_signature:
        reason_codes.append("source:untrusted_unsigned")
    if conflicts_with_prior_provenance:
        reason_codes.append("provenance:conflicting_source")
    return MemoryContaminationVerdict(
        ruleset_version=CONTAMINATION_RULESET_VERSION,
        quarantined=bool(reason_codes),
        reason_codes=reason_codes,
    )


__all__ = [
    "CONTAMINATION_RULESET_VERSION",
    "MemoryContaminationVerdict",
    "evaluate_memory_write_contamination",
]
