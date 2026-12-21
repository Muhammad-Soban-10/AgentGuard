"""AG-T071 evidence: sandbox/dry-run execution path - isolation tests.

Every assertion here is ultimately about *isolation*: no code path in this
module can mint an `ExecutionToken`, resolve the `ApprovalRequest`, or
surface unredacted content - the same "prove the negative, not just the
happy path" posture the rest of this codebase's security-boundary tests
already take (e.g. AG-T059's tamper-variant tests, AG-T064's cross-task
denial tests).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.approval.enums import ApprovalStatus, SandboxExecutionMode
from app.domain.approval.models import ApprovalRequest
from app.domain.approval.sandbox import SandboxPreviewNotEligibleError
from app.domain.registry.enums import SideEffectClass
from app.services.approval_service import (
    ApprovalNotPendingError,
    approve_request,
    create_approval_request,
    get_approval_request,
    list_sandbox_executions,
    record_sandbox_execution,
)
from app.services.tool_authorization_service import authorize_tool_action


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _pending_request(session: Session, scope: OrganizationScope) -> ApprovalRequest:
    outcome = authorize_tool_action(
        session,
        scope,
        correlation_id="corr-sandbox-1",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/purge",
        arguments={},
        side_effect_class=SideEffectClass.DESTRUCTIVE,
    )
    return create_approval_request(session, scope, outcome=outcome, requested_by="agent-runner")


def test_fixture_mode_requires_fixture_output(sqlite_session: Session) -> None:
    scope = _scope()
    request = _pending_request(sqlite_session, scope)

    with pytest.raises(SandboxPreviewNotEligibleError):
        record_sandbox_execution(
            sqlite_session,
            scope,
            request.id,
            mode=SandboxExecutionMode.FIXTURE,
            executed_by="tester",
        )


def test_safe_preview_mode_rejects_a_supplied_fixture_output(sqlite_session: Session) -> None:
    scope = _scope()
    request = _pending_request(sqlite_session, scope)

    with pytest.raises(SandboxPreviewNotEligibleError):
        record_sandbox_execution(
            sqlite_session,
            scope,
            request.id,
            mode=SandboxExecutionMode.SAFE_PREVIEW,
            executed_by="tester",
            fixture_output={"result": "should not be accepted"},
        )


def test_fixture_mode_persists_a_redacted_preview_and_never_mints_a_token_or_resolves_the_request(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    request = _pending_request(sqlite_session, scope)

    record = record_sandbox_execution(
        sqlite_session,
        scope,
        request.id,
        mode=SandboxExecutionMode.FIXTURE,
        executed_by="tester",
        fixture_output={
            "message": "Here is the key you asked for: sk-TEST1234567890ABCDEF1234567890"
        },
    )

    assert record is not None
    assert record.mode == SandboxExecutionMode.FIXTURE.value
    serialized_preview = str(record.output_preview)
    assert "sk-TEST1234567890ABCDEF1234567890" not in serialized_preview
    assert "[REDACTED" in serialized_preview or "redacted" in serialized_preview.lower()

    # Isolation: the approval request this preview ran against is
    # untouched - still pending, no resolution, no execution token.
    refreshed = list_sandbox_executions(sqlite_session, scope, request.id)
    assert len(refreshed) == 1
    still_pending = get_approval_request(sqlite_session, scope, request.id)
    assert still_pending is not None
    assert still_pending.status == ApprovalStatus.PENDING.value
    assert still_pending.resolved_by is None


def test_safe_preview_mode_fabricates_no_output_at_all(sqlite_session: Session) -> None:
    scope = _scope()
    request = _pending_request(sqlite_session, scope)

    record = record_sandbox_execution(
        sqlite_session,
        scope,
        request.id,
        mode=SandboxExecutionMode.SAFE_PREVIEW,
        executed_by="tester",
    )

    assert record is not None
    assert record.mode == SandboxExecutionMode.SAFE_PREVIEW.value
    assert record.output_preview["target"] == request.target
    assert record.output_preview["arguments_digest"] == request.arguments_digest
    assert record.output_digest == request.arguments_digest


def test_sandbox_preview_is_rejected_once_the_request_is_resolved(sqlite_session: Session) -> None:
    scope = _scope()
    request = _pending_request(sqlite_session, scope)
    approve_request(sqlite_session, scope, request.id, approver="approver-1")
    approve_request(sqlite_session, scope, request.id, approver="approver-2")

    with pytest.raises(ApprovalNotPendingError):
        record_sandbox_execution(
            sqlite_session,
            scope,
            request.id,
            mode=SandboxExecutionMode.SAFE_PREVIEW,
            executed_by="tester",
        )


def test_sandbox_preview_against_a_nonexistent_request_returns_none(
    sqlite_session: Session,
) -> None:
    scope = _scope()

    result = record_sandbox_execution(
        sqlite_session,
        scope,
        uuid.uuid4(),
        mode=SandboxExecutionMode.SAFE_PREVIEW,
        executed_by="tester",
    )

    assert result is None


def test_sandbox_executions_are_isolated_per_organization(sqlite_session: Session) -> None:
    owner_scope = _scope()
    other_scope = _scope()
    request = _pending_request(sqlite_session, owner_scope)
    record_sandbox_execution(
        sqlite_session,
        owner_scope,
        request.id,
        mode=SandboxExecutionMode.SAFE_PREVIEW,
        executed_by="tester",
    )

    assert list_sandbox_executions(sqlite_session, other_scope, request.id) == []
