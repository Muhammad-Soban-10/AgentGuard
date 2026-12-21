"""AI Detection/Investigation/Assurance vocabulary (AG-T073-T080; spec
module 11, ADR-0001)."""

from __future__ import annotations

from enum import StrEnum


class FindingCategory(StrEnum):
    """Which control surface a `Finding` came from - one member per
    upstream module this module correlates signals from (AG-T074's task
    wording: "prompt, context, tool, memory and output signals")."""

    PROMPT_INJECTION = "prompt_injection"
    RAG_INTEGRITY = "rag_integrity"
    TOOL_AUTHORIZATION = "tool_authorization"
    MEMORY_ISOLATION = "memory_isolation"
    OUTPUT_DLP = "output_dlp"
    MCP_TRUST = "mcp_trust"
    OTHER = "other"


class FindingSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Ordinal rank for "the incident's severity is its worst finding's
# severity" (AG-T074) and for coverage-score comparisons (AG-T078) -
# mirrors `tool_authorization.policy_engine._ACTION_RANK`'s shape.
_SEVERITY_RANK: dict[FindingSeverity, int] = {
    FindingSeverity.LOW: 0,
    FindingSeverity.MEDIUM: 1,
    FindingSeverity.HIGH: 2,
    FindingSeverity.CRITICAL: 3,
}


def max_severity(severities: list[FindingSeverity]) -> FindingSeverity:
    """The highest-ranked severity in `severities`; `LOW` if empty."""
    if not severities:
        return FindingSeverity.LOW
    return max(severities, key=lambda value: _SEVERITY_RANK[value])


class FindingStatus(StrEnum):
    """A `Finding`'s lifecycle state (AG-T073). `RESOLVED`/`FALSE_POSITIVE`
    are terminal - once reached, a further transition call is a safe
    no-op, the same idempotent-and-final shape `ApprovalStatus` (AG-T070)
    already established. `OPEN` and `ACKNOWLEDGED` are both non-terminal;
    an analyst may move between them freely while investigating."""

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    FALSE_POSITIVE = "false_positive"


class IncidentStatus(StrEnum):
    """An `Incident`'s lifecycle state (AG-T074), the same three
    non-`FALSE_POSITIVE` states `FindingStatus` uses - an incident is a
    grouping of findings, not itself a detector output, so it has no
    false-positive state of its own."""

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class ExportFormat(StrEnum):
    CSV = "csv"
    JSON = "json"
    PDF = "pdf"


class ExportStatus(StrEnum):
    """An `ExportJob`'s lifecycle (AG-T080). Modeled as an explicit state
    machine - `PENDING` -> `RUNNING` -> `COMPLETED`/`FAILED` - so a caller
    always polls the same shape regardless of whether the job happens to
    run inline (as this batch's API does; `workers/` has no database
    access wired yet, see the module's service docstring) or is later
    picked up by a real background worker without changing this
    contract."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


__all__ = [
    "ExportFormat",
    "ExportStatus",
    "FindingCategory",
    "FindingSeverity",
    "FindingStatus",
    "IncidentStatus",
    "max_severity",
]
