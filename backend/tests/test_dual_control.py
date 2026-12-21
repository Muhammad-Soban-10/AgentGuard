"""AG-T072 evidence: dual control, timeout, cancellation and rollback
metadata - "Approval timeout/cancel tests"."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.approval.dual_control import determine_required_approvals, is_approval_expired
from app.domain.registry.enums import SideEffectClass
from app.services.approval_service import (
    approve_request,
    cancel_request,
    create_approval_request,
    deny_request,
    get_approval_request,
    list_approval_decisions,
    list_pending_approvals,
)
from app.services.tool_authorization_service import ToolAuthorizationOutcome, authorize_tool_action


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _dual_control_outcome(session: Session, scope: OrganizationScope) -> ToolAuthorizationOutcome:
    return authorize_tool_action(
        session,
        scope,
        correlation_id="corr-dual",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/purge",
        arguments={},
        side_effect_class=SideEffectClass.DESTRUCTIVE,
    )


def _single_control_outcome(session: Session, scope: OrganizationScope) -> ToolAuthorizationOutcome:
    return authorize_tool_action(
        session,
        scope,
        correlation_id="corr-single",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="https://api.example.test/transfer",
        arguments={},
        side_effect_class=SideEffectClass.WRITE,
    )


# --- determine_required_approvals (pure) ------------------------------------


def test_an_irreversible_destructive_decision_requires_two_approvers() -> None:
    assert determine_required_approvals(["risk:side_effect:destructive", "risk:irreversible"]) == 2


@pytest.mark.parametrize(
    "reason_codes",
    [
        [],
        ["risk:irreversible"],  # unconditional on every unprofiled tool - not enough alone
        ["risk:side_effect:destructive"],  # reversible destructive - not enough alone
        ["risk:side_effect:write", "risk:irreversible", "classification:external_destination"],
    ],
)
def test_every_other_combination_requires_only_one_approver(reason_codes: list[str]) -> None:
    assert determine_required_approvals(reason_codes) == 1


# --- is_approval_expired (pure) ----------------------------------------------


def test_is_approval_expired_boundary() -> None:
    expires_at = datetime(2026, 1, 1, tzinfo=UTC)
    assert (
        is_approval_expired(expires_at=expires_at, now=datetime(2025, 12, 31, tzinfo=UTC)) is False
    )
    assert is_approval_expired(expires_at=expires_at, now=expires_at) is True
    assert is_approval_expired(expires_at=expires_at, now=datetime(2026, 1, 2, tzinfo=UTC)) is True


# --- dual control end-to-end --------------------------------------------------


def test_a_single_approval_does_not_resolve_a_dual_control_request(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _dual_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    assert request.required_approvals == 2

    result = approve_request(sqlite_session, scope, request.id, approver="approver-1")

    assert result is not None
    assert result.status == "pending"
    assert result.resolved_by is None
    decisions = list_approval_decisions(sqlite_session, scope, request.id)
    assert [d.approver for d in decisions] == ["approver-1"]


def test_a_second_distinct_approver_resolves_a_dual_control_request(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    outcome = _dual_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    approve_request(sqlite_session, scope, request.id, approver="approver-1")

    result = approve_request(sqlite_session, scope, request.id, approver="approver-2")

    assert result is not None
    assert result.status == "approved"
    assert result.resolved_by == "approver-2"


def test_the_same_approver_approving_twice_only_counts_once(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _dual_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    approve_request(sqlite_session, scope, request.id, approver="approver-1")

    result = approve_request(sqlite_session, scope, request.id, approver="approver-1")

    assert result is not None
    assert result.status == "pending"
    decisions = list_approval_decisions(sqlite_session, scope, request.id)
    assert len(decisions) == 1


def test_a_single_deny_resolves_a_dual_control_request_immediately(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _dual_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    approve_request(sqlite_session, scope, request.id, approver="approver-1")

    result = deny_request(sqlite_session, scope, request.id, approver="approver-2")

    assert result is not None
    assert result.status == "denied"


def test_a_single_control_request_resolves_on_the_first_approval(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    assert request.required_approvals == 1

    result = approve_request(sqlite_session, scope, request.id, approver="approver-1")

    assert result is not None
    assert result.status == "approved"


# --- timeout -------------------------------------------------------------------


def test_a_decision_after_the_deadline_expires_the_request_instead_of_applying(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)
    now = datetime.now(UTC)
    request = create_approval_request(
        sqlite_session,
        scope,
        outcome=outcome,
        requested_by="agent-runner",
        ttl=timedelta(seconds=1),
        now=now,
    )

    too_late = now + timedelta(seconds=2)
    result = approve_request(sqlite_session, scope, request.id, approver="approver-1", now=too_late)

    assert result is not None
    assert result.status == "expired"
    assert result.resolved_by is None


def test_listing_the_pending_queue_sweeps_expired_requests_out(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)
    now = datetime.now(UTC)
    request = create_approval_request(
        sqlite_session,
        scope,
        outcome=outcome,
        requested_by="agent-runner",
        ttl=timedelta(seconds=1),
        now=now,
    )

    queue = list_pending_approvals(sqlite_session, scope, now=now + timedelta(seconds=2))

    assert queue == []
    still_there = list_pending_approvals(sqlite_session, scope, now=now + timedelta(seconds=2))
    assert still_there == []
    # Confirm it was actually persisted as expired, not merely filtered out
    # of this one response.
    row = get_approval_request(sqlite_session, scope, request.id)
    assert row is not None
    assert row.status == "expired"


# --- cancellation ----------------------------------------------------------------


def test_cancel_withdraws_a_pending_request(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )

    result = cancel_request(sqlite_session, scope, request.id, cancelled_by="approver-1")

    assert result is not None
    assert result.status == "cancelled"
    assert result.resolved_by == "approver-1"


def test_cancel_is_idempotent_and_never_flips_an_already_resolved_request(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)
    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )
    approve_request(sqlite_session, scope, request.id, approver="approver-1")

    result = cancel_request(sqlite_session, scope, request.id, cancelled_by="approver-2")

    assert result is not None
    assert result.status == "approved"  # unchanged - cancel never flips a resolved request


def test_cancel_against_a_nonexistent_request_returns_none(sqlite_session: Session) -> None:
    scope = _scope()

    assert cancel_request(sqlite_session, scope, uuid.uuid4(), cancelled_by="approver-1") is None


# --- rollback plan -----------------------------------------------------------------


def test_rollback_plan_is_recorded_verbatim_at_creation(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)
    plan: dict[str, object] = {
        "steps": ["revoke the grant", "notify the data owner"],
        "owner": "platform-team",
    }

    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner", rollback_plan=plan
    )

    assert request.rollback_plan == plan


def test_rollback_plan_is_optional(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = _single_control_outcome(sqlite_session, scope)

    request = create_approval_request(
        sqlite_session, scope, outcome=outcome, requested_by="agent-runner"
    )

    assert request.rollback_plan is None
