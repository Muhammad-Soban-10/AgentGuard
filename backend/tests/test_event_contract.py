"""Spec §5.7 evidence: the canonical published-event contract.

`project-manifest.yaml` declared `events_schema_version: 1` from the start,
but nothing produced the §5.7 envelope - the outbox published AgentGuard's
own internal row shape. These tests pin the published shape so a downstream
consumer can depend on it, and pin the property that makes it safe to
publish at all: the internal payload is summarized, never forwarded.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.gateway_events.contract import (
    EVENT_SCHEMA_VERSION,
    EVENT_TYPE_RECORD_CHANGED,
    SOURCE_PROJECT,
    build_published_event,
    payload_digest,
)
from app.services import gateway_events_service

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")

_SENSITIVE_PAYLOAD: dict[str, object] = {
    "prompt": "my password is hunter2 and my card is 4111111111111111",
    "tool_arguments": {"target": "svc://payments", "amount_cents": 5000},
}


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(ORG_ID))


def test_published_event_has_exactly_the_fields_5_7_specifies() -> None:
    event = build_published_event(
        organization_id=ORG_ID,
        subject_type="gateway_event",
        subject_id=uuid.uuid4(),
        correlation_id="corr-1",
        internal_event_type="prompt",
        payload={"a": 1},
    )

    body = json.loads(event.to_json())
    assert set(body) == {
        "event_id",
        "event_type",
        "source_project",
        "organization_id",
        "occurred_at",
        "schema_version",
        "subject",
        "data",
        "correlation_id",
    }
    assert body["event_type"] == EVENT_TYPE_RECORD_CHANGED
    assert body["source_project"] == SOURCE_PROJECT
    assert body["schema_version"] == EVENT_SCHEMA_VERSION
    assert set(body["subject"]) == {"type", "id"}
    assert "safe_summary" in body["data"]


def test_the_declared_schema_version_matches_the_project_manifest() -> None:
    """A consumer branches on `schema_version`; the manifest is what tells
    it which version to expect. They must not drift."""
    from pathlib import Path

    manifest = Path(__file__).resolve().parents[2] / "project-manifest.yaml"
    text = manifest.read_text(encoding="utf-8")
    assert f"schema_version: {EVENT_SCHEMA_VERSION}" in text


def test_the_published_data_carries_a_summary_never_the_payload() -> None:
    """The one property that makes publishing safe: a gateway event's
    payload is exactly where prompt and tool-argument content lives, so it
    must not travel."""
    event = build_published_event(
        organization_id=ORG_ID,
        subject_type="gateway_event",
        subject_id=uuid.uuid4(),
        correlation_id="corr-1",
        internal_event_type="prompt",
        payload=_SENSITIVE_PAYLOAD,
    )

    serialized = event.to_json()
    assert "hunter2" not in serialized
    assert "4111111111111111" not in serialized
    assert "svc://payments" not in serialized
    # What a consumer does get: which keys existed, and a digest it can use
    # to prove two events describe identical content.
    assert event.data["payload_keys"] == ["prompt", "tool_arguments"]
    assert event.data["payload_digest"] == payload_digest(_SENSITIVE_PAYLOAD)


def test_the_digest_is_stable_across_key_ordering() -> None:
    reordered = {
        "tool_arguments": _SENSITIVE_PAYLOAD["tool_arguments"],
        "prompt": _SENSITIVE_PAYLOAD["prompt"],
    }
    assert payload_digest(_SENSITIVE_PAYLOAD) == payload_digest(reordered)


def test_the_digest_changes_when_content_changes() -> None:
    changed = {**_SENSITIVE_PAYLOAD, "prompt": "something else"}
    assert payload_digest(_SENSITIVE_PAYLOAD) != payload_digest(changed)


def test_translating_a_stored_record_preserves_correlation_and_identity(
    sqlite_session: object,
) -> None:
    """Re-publishing the same record - which the outbox's bounded retry can
    legitimately do - must produce the same `event_id`, so a consumer can
    de-duplicate."""
    from sqlalchemy.orm import Session

    assert isinstance(sqlite_session, Session)

    record, _outbox, _created = gateway_events_service.record_gateway_event(
        sqlite_session,
        _scope(),
        correlation_id="corr-42",
        session_id="sess-1",
        action_id="act-1",
        event_type="prompt",
        payload=_SENSITIVE_PAYLOAD,
    )
    sqlite_session.flush()

    first = gateway_events_service.to_published_event(record)
    second = gateway_events_service.to_published_event(record)

    assert first.event_id == second.event_id == record.id
    assert first.correlation_id == "corr-42"
    assert first.organization_id == ORG_ID
    assert first.subject.type == "gateway_event"
    assert first.subject.id == str(record.id)
    assert isinstance(first.occurred_at, datetime)
    assert first.occurred_at.tzinfo is not None or first.occurred_at == record.created_at
    assert "hunter2" not in first.to_json()


def test_occurred_at_defaults_to_now_in_utc() -> None:
    event = build_published_event(
        organization_id=ORG_ID,
        subject_type="gateway_event",
        subject_id=uuid.uuid4(),
        correlation_id="c",
        internal_event_type="prompt",
        payload={},
    )
    assert event.occurred_at.tzinfo is not None
    assert abs((datetime.now(UTC) - event.occurred_at).total_seconds()) < 5
