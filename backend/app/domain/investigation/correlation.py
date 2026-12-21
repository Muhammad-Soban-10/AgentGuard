"""Event correlation (AG-T074).

Groups open/acknowledged findings ("prompt, context, tool, memory and
output signals" - the task's own wording, and exactly the categories
AG-T073's `FindingCategory` enumerates) by `session_id` into incident
drafts. Pure and stateless - `investigation_service.sync_incident_for_
session` is the one function that turns a draft into a persisted/updated
`Incident` row, the same "pure grouping function, one persisting service
call" split `memory_security`/`output_validation` already established for
their own domain logic.

Findings with no `session_id` are not correlatable by this module's
definition of "incident" and are simply excluded, not grouped under a
sentinel - an incident that could never be looked up by a real session id
would be worse than no incident at all.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.domain.investigation.enums import FindingSeverity, max_severity


class IncidentDraft(BaseModel):
    """One session's worth of correlated open findings, not yet persisted."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    finding_ids: list[str]
    severity: FindingSeverity


class FindingSignal(BaseModel):
    """The minimal shape `correlate_findings_into_incidents` needs from a
    `Finding` row - kept separate from the ORM entity so this module has
    no SQLAlchemy dependency at all. Public so callers/tests can build one
    without going through the ORM."""

    model_config = ConfigDict(extra="forbid")

    id: str
    session_id: str | None
    severity: FindingSeverity


def correlate_findings_into_incidents(findings: list[FindingSignal]) -> list[IncidentDraft]:
    """Group correlatable findings by session, in first-seen order."""
    order: list[str] = []
    grouped: dict[str, list[FindingSignal]] = {}
    for finding in findings:
        if finding.session_id is None:
            continue
        if finding.session_id not in grouped:
            grouped[finding.session_id] = []
            order.append(finding.session_id)
        grouped[finding.session_id].append(finding)

    return [
        IncidentDraft(
            session_id=session_id,
            finding_ids=[f.id for f in grouped[session_id]],
            severity=max_severity([f.severity for f in grouped[session_id]]),
        )
        for session_id in order
    ]


__all__ = ["FindingSignal", "IncidentDraft", "correlate_findings_into_incidents"]
