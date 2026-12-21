"""AG-T073/T074/T075/T076 evidence (service layer): finding dedup and
lifecycle transitions, incident correlation/sync, the session timeline,
and investigation notes - all against a real (SQLite) database session,
not mocks.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.investigation.enums import (
    FindingCategory,
    FindingSeverity,
    FindingStatus,
    IncidentStatus,
)
from app.domain.investigation.models import Finding
from app.services.investigation_service import (
    acknowledge_finding,
    add_note,
    get_finding,
    get_incident,
    get_session_timeline,
    list_notes,
    mark_false_positive,
    record_finding,
    resolve_finding,
    sync_incident_for_session,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _record(
    session: Session,
    scope: OrganizationScope,
    *,
    session_id: uuid.UUID | None = None,
    detail_digest: str = "digest-1",
    category: FindingCategory = FindingCategory.OUTPUT_DLP,
    severity: FindingSeverity = FindingSeverity.HIGH,
    correlation_id: str | None = "corr-1",
    now: datetime | None = None,
) -> Finding:
    return record_finding(
        session,
        scope,
        category=category,
        severity=severity,
        confidence=0.9,
        title="Leaked secret detected",
        summary="A synthetic API key was found in an output.",
        rule_version="1",
        detail_digest=detail_digest,
        session_id=session_id,
        correlation_id=correlation_id,
        now=now,
    )


# --- record_finding dedup (AG-T073) -----------------------------------------


def test_recording_the_same_condition_twice_dedupes_and_bumps_occurrence_count(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    first = _record(sqlite_session, scope, session_id=session_id)
    second = _record(sqlite_session, scope, session_id=session_id)

    assert first.id == second.id
    assert second.occurrence_count == 2


def test_a_different_detail_digest_creates_a_distinct_finding(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    first = _record(sqlite_session, scope, session_id=session_id, detail_digest="digest-a")
    second = _record(sqlite_session, scope, session_id=session_id, detail_digest="digest-b")

    assert first.id != second.id


def test_a_repeat_of_a_resolved_finding_reopens_it(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    finding = _record(sqlite_session, scope, session_id=session_id)
    resolved = resolve_finding(sqlite_session, scope, finding.id)
    assert resolved is not None
    assert resolved.status == FindingStatus.RESOLVED.value

    reopened = _record(sqlite_session, scope, session_id=session_id)
    assert reopened.id == finding.id
    assert reopened.status == FindingStatus.OPEN.value
    assert reopened.occurrence_count == 2


def test_findings_are_isolated_by_organization(sqlite_session: Session) -> None:
    scope_a = _scope()
    scope_b = _scope()
    finding = _record(sqlite_session, scope_a)
    assert get_finding(sqlite_session, scope_b, finding.id) is None
    assert get_finding(sqlite_session, scope_a, finding.id) is not None


# --- finding lifecycle transitions (AG-T073) --------------------------------


def test_acknowledge_then_resolve_is_a_normal_transition_path(sqlite_session: Session) -> None:
    scope = _scope()
    finding = _record(sqlite_session, scope)

    acknowledged = acknowledge_finding(sqlite_session, scope, finding.id)
    assert acknowledged is not None
    assert acknowledged.status == FindingStatus.ACKNOWLEDGED.value

    resolved = resolve_finding(sqlite_session, scope, finding.id)
    assert resolved is not None
    assert resolved.status == FindingStatus.RESOLVED.value


def test_a_terminal_finding_status_transition_is_a_safe_no_op(sqlite_session: Session) -> None:
    scope = _scope()
    finding = _record(sqlite_session, scope)
    resolve_finding(sqlite_session, scope, finding.id)

    still_resolved = acknowledge_finding(sqlite_session, scope, finding.id)
    assert still_resolved is not None
    assert still_resolved.status == FindingStatus.RESOLVED.value


def test_mark_false_positive_is_terminal(sqlite_session: Session) -> None:
    scope = _scope()
    finding = _record(sqlite_session, scope)
    marked = mark_false_positive(sqlite_session, scope, finding.id)
    assert marked is not None
    assert marked.status == FindingStatus.FALSE_POSITIVE.value

    unchanged = resolve_finding(sqlite_session, scope, finding.id)
    assert unchanged is not None
    assert unchanged.status == FindingStatus.FALSE_POSITIVE.value


def test_transitioning_a_missing_finding_returns_none(sqlite_session: Session) -> None:
    scope = _scope()
    assert acknowledge_finding(sqlite_session, scope, uuid.uuid4()) is None


# --- session timeline (AG-T075) ---------------------------------------------


def test_session_timeline_returns_every_finding_for_the_session_in_order(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    other_session_id = uuid.uuid4()
    first = _record(sqlite_session, scope, session_id=session_id, detail_digest="d1")
    second = _record(sqlite_session, scope, session_id=session_id, detail_digest="d2")
    _record(sqlite_session, scope, session_id=other_session_id, detail_digest="d3")

    timeline = get_session_timeline(sqlite_session, scope, session_id)
    assert [f.id for f in timeline] == [first.id, second.id]


def test_resolving_a_finding_still_leaves_it_on_the_timeline(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    finding = _record(sqlite_session, scope, session_id=session_id)
    resolve_finding(sqlite_session, scope, finding.id)

    timeline = get_session_timeline(sqlite_session, scope, session_id)
    assert len(timeline) == 1
    assert timeline[0].status == FindingStatus.RESOLVED.value


# --- incident correlation/sync (AG-T074) ------------------------------------


def test_syncing_a_session_with_no_findings_and_no_existing_incident_returns_none(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    assert sync_incident_for_session(sqlite_session, scope, uuid.uuid4()) is None


def test_syncing_creates_an_incident_covering_every_open_finding(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    low = _record(
        sqlite_session,
        scope,
        session_id=session_id,
        detail_digest="d1",
        severity=FindingSeverity.LOW,
    )
    critical = _record(
        sqlite_session,
        scope,
        session_id=session_id,
        detail_digest="d2",
        severity=FindingSeverity.CRITICAL,
    )

    incident = sync_incident_for_session(sqlite_session, scope, session_id)
    assert incident is not None
    assert incident.status == IncidentStatus.OPEN.value
    assert incident.severity == FindingSeverity.CRITICAL.value
    assert set(incident.finding_ids) == {str(low.id), str(critical.id)}


def test_resyncing_recomputes_rather_than_accumulates(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    first = _record(sqlite_session, scope, session_id=session_id, detail_digest="d1")
    incident = sync_incident_for_session(sqlite_session, scope, session_id)
    assert incident is not None
    assert incident.finding_ids == [str(first.id)]

    second = _record(sqlite_session, scope, session_id=session_id, detail_digest="d2")
    resynced = sync_incident_for_session(sqlite_session, scope, session_id)
    assert resynced is not None
    assert resynced.id == incident.id
    assert set(resynced.finding_ids) == {str(first.id), str(second.id)}


def test_resolving_every_open_finding_closes_out_the_incident(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    finding = _record(sqlite_session, scope, session_id=session_id)
    incident = sync_incident_for_session(sqlite_session, scope, session_id)
    assert incident is not None

    resolve_finding(sqlite_session, scope, finding.id)
    closed = sync_incident_for_session(sqlite_session, scope, session_id)
    assert closed is not None
    assert closed.id == incident.id
    assert closed.status == IncidentStatus.RESOLVED.value


def test_a_new_open_finding_reopens_a_resolved_incident(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    finding = _record(sqlite_session, scope, session_id=session_id, detail_digest="d1")
    sync_incident_for_session(sqlite_session, scope, session_id)
    resolve_finding(sqlite_session, scope, finding.id)
    closed = sync_incident_for_session(sqlite_session, scope, session_id)
    assert closed is not None
    assert closed.status == IncidentStatus.RESOLVED.value

    _record(sqlite_session, scope, session_id=session_id, detail_digest="d2")
    reopened = sync_incident_for_session(sqlite_session, scope, session_id)
    assert reopened is not None
    assert reopened.id == closed.id
    assert reopened.status == IncidentStatus.OPEN.value


def test_get_incident_is_organization_scoped(sqlite_session: Session) -> None:
    scope_a = _scope()
    scope_b = _scope()
    session_id = uuid.uuid4()
    _record(sqlite_session, scope_a, session_id=session_id)
    incident = sync_incident_for_session(sqlite_session, scope_a, session_id)
    assert incident is not None
    assert get_incident(sqlite_session, scope_b, incident.id) is None


# --- investigation notes (AG-T076) ------------------------------------------


def test_notes_are_listed_in_creation_order(sqlite_session: Session) -> None:
    scope = _scope()
    session_id = uuid.uuid4()
    _record(sqlite_session, scope, session_id=session_id)
    incident = sync_incident_for_session(sqlite_session, scope, session_id)
    assert incident is not None

    first = add_note(
        sqlite_session, scope, incident.id, author="analyst-1", note="Looking into this."
    )
    second = add_note(
        sqlite_session, scope, incident.id, author="analyst-1", note="Confirmed a real leak."
    )

    notes = list_notes(sqlite_session, scope, incident.id)
    assert [n.id for n in notes] == [first.id, second.id]
    assert notes[1].note == "Confirmed a real leak."
