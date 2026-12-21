"""AG-T070 evidence: approval queue and change preview service tests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.approval.enums import ApprovalStatus
from app.domain.registry.enums import SideEffectClass
from app.repositories.approval_repository import ApprovalDecisionRepository
from app.services.approval_service import (
    ApprovalNotEligibleError,
    approve_request,
    create_approval_request,
    deny_request,
    get_approval_request,
    list_pending_approvals,
)
from app.services.tool_authorization_service import ToolAuthorizationOutcome, authorize_tool_action


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _approval_eligible_outcome(
    session: Session, scope: OrganizationScope
) -> ToolAuthorizationOutcome:
    """An unprofiled write tool targeting an external destination escalates
    to `approval` (AG-T057's classification-driven escalation) without
    carrying `risk:side_effect:destructive` - so it requires exactly one
    approver (AG-T072's dual-control threshold is 2 only for an
    irreversible *destructive* decision specifically; see
    `_dual_control_outcome` below for that case)."""
    return authorize_tool_action(
        session,
        scope,
        correlation_id="corr-1",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="https://api.example.test/transfer",
        arguments={},
        side_effect_class=SideEffectClass.WRITE,
    )


def _dual_control_outcome(session: Session, scope: OrganizationScope) -> ToolAuthorizationOutcome:
    """An unprofiled destructive tool defaults to non-reversible (AG-T054's
    conservative default): `risk:side_effect:destructive` +
    `risk:irreversible` together trigger AG-T072's 2-approver dual
    control."""
    return authorize_tool_action(
        session,
        scope,
        correlation_id="corr-dual-1",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/purge",
        arguments={},
        side_effect_class=SideEffectClass.DESTRUCTIVE,
    )


def _allow_outcome(session: Session, scope: OrganizationScope) -> ToolAuthorizationOutcome:
    return authorize_tool_action(
        session,
        scope,
        correlation_id="corr-2",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/report.csv",
        arguments={"mode": "read"},
        side_effect_class=SideEffectClass.READ_ONLY,
    )


def test_create_approval_request_from_an_approval_eligible_decision_persists_the_change_preview(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, scope)

    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )

    assert request.status == ApprovalStatus.PENDING.value
    assert request.tool_registry_entry_id == outcome.request.tool_registry_entry_id
    assert request.target == outcome.request.target
    assert request.arguments_digest == outcome.request.arguments_digest
    assert request.requested_by == "agent-runner"
    assert request.risk_summary["action"] == "approval"
    assert request.risk_summary["reason_codes"] == outcome.decision.reason_codes


def test_create_approval_request_from_a_non_approval_decision_raises(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    outcome = _allow_outcome(sqlite_session, scope)

    with pytest.raises(ApprovalNotEligibleError):
        create_approval_request(sqlite_session, scope, outcome=outcome, requested_by="agent-runner")


def test_list_pending_approvals_excludes_already_resolved_requests(sqlite_session: Session) -> None:
    scope = _scope()
    pending_outcome = _approval_eligible_outcome(sqlite_session, scope)
    resolved_outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-3",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="https://api.example.test/transfer-2",
        arguments={},
        side_effect_class=SideEffectClass.WRITE,
    )
    pending = create_approval_request(
        sqlite_session, scope, outcome=pending_outcome, requested_by="agent-runner"
    )
    resolved = create_approval_request(
        sqlite_session, scope, outcome=resolved_outcome, requested_by="agent-runner"
    )
    approve_request(sqlite_session, scope, resolved.id, approver="approver-1")

    queue = list_pending_approvals(sqlite_session, scope)

    assert [row.id for row in queue] == [pending.id]


def test_approve_request_sets_status_and_resolver(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )

    approved = approve_request(sqlite_session, scope, request.id, approver="approver-1")

    assert approved is not None
    assert approved.status == ApprovalStatus.APPROVED.value
    assert approved.resolved_by == "approver-1"
    assert approved.resolved_at is not None


def test_deny_request_sets_status_and_resolver(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )

    denied = deny_request(sqlite_session, scope, request.id, approver="approver-1")

    assert denied is not None
    assert denied.status == ApprovalStatus.DENIED.value
    assert denied.resolved_by == "approver-1"


def test_approving_an_already_approved_request_is_idempotent(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    first = approve_request(sqlite_session, scope, request.id, approver="approver-1")
    assert first is not None

    second = approve_request(sqlite_session, scope, request.id, approver="approver-2")

    assert second is not None
    assert second.status == ApprovalStatus.APPROVED.value
    assert second.resolved_by == "approver-1"  # unchanged - the second call is a no-op


def test_the_same_approver_retrying_the_same_approve_call_never_duplicates_the_decision_record(
    sqlite_session: Session,
) -> None:
    """AG-T088 fault-injection evidence: a caller that retries an approve
    call after perceiving a timeout (the response never arrived, but the
    write already committed server-side) must not produce a second,
    duplicate `ApprovalDecisionRecord` for the same approver, and must not
    re-resolve the request a second time. This is a stronger, more direct
    proof than `test_approving_an_already_approved_request_is_idempotent`
    above (which only checks a *different* approver's later call doesn't
    re-resolve the request) - this drives the *identical* call three times
    in a row and inspects the underlying decision-record table directly."""
    scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )

    first = approve_request(sqlite_session, scope, request.id, approver="approver-1")
    second = approve_request(sqlite_session, scope, request.id, approver="approver-1")
    third = approve_request(sqlite_session, scope, request.id, approver="approver-1")

    assert first is not None and second is not None and third is not None
    assert (first.status, second.status, third.status) == (
        ApprovalStatus.APPROVED.value,
        ApprovalStatus.APPROVED.value,
        ApprovalStatus.APPROVED.value,
    )
    assert first.resolved_at == second.resolved_at == third.resolved_at

    decisions = ApprovalDecisionRepository(sqlite_session, scope).list_for_request(request.id)
    assert len(decisions) == 1, "a retried approve call must not create a second decision record"


def test_denying_an_already_approved_request_never_flips_it(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    approve_request(sqlite_session, scope, request.id, approver="approver-1")

    result = deny_request(sqlite_session, scope, request.id, approver="approver-2")

    assert result is not None
    assert result.status == ApprovalStatus.APPROVED.value  # still approved, never flipped


def test_resolving_a_nonexistent_request_returns_none(sqlite_session: Session) -> None:
    scope = _scope()

    assert approve_request(sqlite_session, scope, uuid.uuid4(), approver="approver-1") is None


def test_an_approval_request_is_isolated_per_organization(sqlite_session: Session) -> None:
    owner_scope = _scope()
    other_scope = _scope()
    outcome = _approval_eligible_outcome(sqlite_session, owner_scope)
    request = create_approval_request(
        sqlite_session, owner_scope, outcome=outcome, requested_by="agent-runner"
    )

    assert get_approval_request(sqlite_session, other_scope, request.id) is None
    assert list_pending_approvals(sqlite_session, other_scope) == []
