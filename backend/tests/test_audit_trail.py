"""Spec §8.5 / FR-039 evidence: the append-only audit trail.

Three claims, each tested against real rows rather than asserted:

1. **Append-only means append-only.** Updating or deleting a stored audit
   record raises, so a service cannot quietly rewrite history.
2. **Privileged actions actually produce rows.** A policy activation, an
   approval decision and a delegation grant each leave an audit record with
   the actor, target, result and a safe change summary.
3. **Sensitive values never land in the trail.** An audit table is
   long-retention and immutable, so a secret that reaches it cannot be
   edited out - the summary is scanned before it is written.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.core.pagination import PageParams
from app.domain.audit.enums import AuditAction, AuditResult
from app.domain.audit.models import AuditImmutableError, AuditRecord
from app.main import app
from app.repositories.audit_repository import AuditRecordRepository
from app.services import audit_service

ORG_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ORG_ID = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def client(sqlite_session: Session) -> Generator[TestClient, None, None]:
    def _get_db_override() -> Generator[Session, None, None]:
        try:
            yield sqlite_session
        except Exception:
            sqlite_session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_db_override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _scope(organization_id: str = ORG_ID) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(uuid.UUID(organization_id)))


def _headers(
    issue_token: Callable[..., str], *, roles: list[str], organization_id: str = ORG_ID
) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(roles=roles, organization_id=organization_id)}"}


def _record(session: Session, **overrides: object) -> AuditRecord:
    kwargs: dict[str, object] = {
        "actor": "subject-1",
        "action": AuditAction.POLICY_CHANGE,
        "target_type": "policy_version",
        "target_id": uuid.uuid4(),
    }
    kwargs.update(overrides)
    return audit_service.record(session, _scope(), **kwargs)  # type: ignore[arg-type]


# --- append-only ------------------------------------------------------------


def test_an_audit_record_cannot_be_updated(sqlite_session: Session) -> None:
    entry = _record(sqlite_session)
    sqlite_session.flush()

    entry.reason = "rewritten"
    with pytest.raises(AuditImmutableError):
        sqlite_session.flush()
    sqlite_session.rollback()


def test_an_audit_record_cannot_be_deleted(sqlite_session: Session) -> None:
    entry = _record(sqlite_session)
    sqlite_session.flush()

    sqlite_session.delete(entry)
    with pytest.raises(AuditImmutableError):
        sqlite_session.flush()
    sqlite_session.rollback()


def test_a_correction_is_a_new_record_referencing_the_original(sqlite_session: Session) -> None:
    """The prescribed way to correct the trail: append, never rewrite."""
    original = _record(sqlite_session, reason="approved in error")
    sqlite_session.flush()

    correction = _record(
        sqlite_session,
        reason="correction",
        change_summary={"corrects_audit_record": str(original.id)},
    )
    sqlite_session.flush()

    assert correction.id != original.id
    assert correction.change_summary["corrects_audit_record"] == str(original.id)


# --- redaction --------------------------------------------------------------


def test_a_secret_in_a_change_summary_is_redacted_before_it_is_stored(
    sqlite_session: Session,
) -> None:
    """A long-retention, immutable table cannot be scrubbed afterwards, so
    the scan happens on the way in."""
    entry = _record(
        sqlite_session,
        change_summary={"note": "rotated key AKIAIOSFODNN7EXAMPLE for the connector"},
    )
    sqlite_session.flush()

    stored = str(entry.change_summary["note"])
    assert "AKIAIOSFODNN7EXAMPLE" not in stored


def test_an_oversized_summary_value_is_truncated(sqlite_session: Session) -> None:
    entry = _record(sqlite_session, change_summary={"blob": "x" * 5000})
    sqlite_session.flush()

    stored = str(entry.change_summary["blob"])
    assert len(stored) <= audit_service.MAX_SUMMARY_VALUE_LENGTH + len("...[truncated]")
    assert stored.endswith("...[truncated]")


def test_non_string_summary_values_survive_unchanged(sqlite_session: Session) -> None:
    """Counts and flags are the most useful things in a summary; coercing
    them to strings would make them useless for filtering."""
    entry = _record(sqlite_session, change_summary={"count": 7, "ok": True, "missing": None})
    sqlite_session.flush()

    assert entry.change_summary == {"count": 7, "ok": True, "missing": None}


# --- isolation and querying -------------------------------------------------


def test_audit_records_are_organization_scoped(sqlite_session: Session) -> None:
    audit_service.record(
        sqlite_session,
        _scope(ORG_ID),
        actor="a",
        action=AuditAction.EXPORT,
        target_type="export_job",
    )
    audit_service.record(
        sqlite_session,
        _scope(OTHER_ORG_ID),
        actor="b",
        action=AuditAction.EXPORT,
        target_type="export_job",
    )
    sqlite_session.flush()

    rows, total = audit_service.page_audit_records(
        sqlite_session, _scope(ORG_ID), PageParams(limit=50)
    )
    assert total == 1
    assert [row.actor for row in rows] == ["a"]


def test_filtering_by_action_and_result(sqlite_session: Session) -> None:
    audit_service.record(
        sqlite_session,
        _scope(),
        actor="a",
        action=AuditAction.APPROVAL,
        target_type="approval_request",
        result=AuditResult.DENIED,
    )
    audit_service.record(
        sqlite_session,
        _scope(),
        actor="a",
        action=AuditAction.POLICY_CHANGE,
        target_type="policy_version",
    )
    sqlite_session.flush()

    denied, total = audit_service.page_audit_records(
        sqlite_session, _scope(), PageParams(limit=50), result=AuditResult.DENIED
    )
    assert total == 1
    assert denied[0].action == AuditAction.APPROVAL.value


def test_history_for_one_target_is_ordered_oldest_first(sqlite_session: Session) -> None:
    target = uuid.uuid4()
    base = datetime(2026, 1, 1, tzinfo=UTC)
    repo = AuditRecordRepository(sqlite_session, _scope())
    # `created_at` is set at construction, not after insert: assigning it to
    # an already-persisted row would be an UPDATE, which this table forbids
    # by design - the immutability guard applies to tests too.
    for index in range(3):
        repo.add(
            AuditRecord(
                actor="subject-1",
                action=AuditAction.POLICY_CHANGE.value,
                target_type="policy_version",
                target_id=str(target),
                result=AuditResult.SUCCESS.value,
                reason=f"step-{index}",
                change_summary={},
                created_at=base + timedelta(minutes=index),
            )
        )
    sqlite_session.flush()

    history = audit_service.list_for_target(sqlite_session, _scope(), "policy_version", target)
    assert [row.reason for row in history] == ["step-0", "step-1", "step-2"]


# --- HTTP surface -----------------------------------------------------------


def test_the_audit_api_requires_the_audit_read_permission(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    denied = client.get("/api/v1/audit/records", headers=_headers(issue_token, roles=["analyst"]))
    assert denied.status_code == 403

    allowed = client.get("/api/v1/audit/records", headers=_headers(issue_token, roles=["auditor"]))
    assert allowed.status_code == 200


def test_activating_a_policy_writes_an_audit_record(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    policy_id = f"policy-{uuid.uuid4()}"

    imported = client.post(
        "/api/v1/policy-admin/versions",
        json={
            "policy_id": policy_id,
            "content": {
                "policy_id": policy_id,
                "version": 1,
                "rules": [
                    {
                        "name": "high-risk-tools",
                        "when": {"side_effect_class": "high_risk"},
                        "decision": "REQUIRE_APPROVAL",
                    }
                ],
            },
            "change_summary": "initial import",
        },
        headers=admin,
    )
    assert imported.status_code == 201, imported.text
    version = imported.json()["version"]

    activated = client.post(
        f"/api/v1/policy-admin/policies/{policy_id}/activate",
        json={"version": version},
        headers=admin,
    )
    assert activated.status_code == 200, activated.text

    records = client.get(
        "/api/v1/audit/records?action=policy_change&limit=50", headers=admin
    ).json()["items"]
    reasons = {row["reason"] for row in records}
    assert "policy version imported" in reasons
    assert "policy version activated" in reasons

    activation = next(row for row in records if row["reason"] == "policy version activated")
    assert activation["result"] == "success"
    assert activation["change_summary"]["policy_id"] == policy_id
    assert activation["change_summary"]["activated_version"] == version
    # The request id ties the audit row back to the exact HTTP call.
    assert activation["request_id"]


def test_issuing_a_delegation_grant_is_audited_as_a_permission_change(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    now = datetime.now(UTC)

    session_response = client.post(
        "/api/v1/agent-sessions",
        json={
            "agent_id": str(uuid.uuid4()),
            "subject": "user-1",
            "task": "triage",
            "purpose": "handle inbound tickets",
            "expires_at": (now + timedelta(hours=1)).isoformat(),
        },
        headers=admin,
    )
    assert session_response.status_code == 201, session_response.text
    session_id = session_response.json()["id"]

    grant = client.post(
        "/api/v1/delegations",
        json={
            "session_id": session_id,
            "actions": ["read_status"],
            "resources": ["svc://tickets"],
            "data_classes": ["internal"],
            "valid_from": now.isoformat(),
            "valid_until": (now + timedelta(minutes=30)).isoformat(),
        },
        headers=admin,
    )
    assert grant.status_code == 201, grant.text

    records = client.get("/api/v1/audit/records?action=permission_change", headers=admin).json()[
        "items"
    ]
    assert any(row["reason"] == "delegation grant issued" for row in records)
    issued = next(row for row in records if row["reason"] == "delegation grant issued")
    assert issued["change_summary"]["actions"] == "read_status"
    assert issued["target_type"] == "delegation_grant"
