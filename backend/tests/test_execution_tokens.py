"""AG-T059 evidence: expiry/replay/tamper tests.

`issue_execution_token` only mints from an `allow`/`sandbox` decision
(ADR-0003); `validate_and_consume_token` is the single-use validator,
covered here against all three named failure modes plus the legitimate
path.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.tool_authorization.canonical_request import (
    ToolAuthorizationRequest,
    build_authorization_request,
)
from app.domain.tool_authorization.enums import PolicyAction
from app.domain.tool_authorization.policy_engine import PolicyDecision
from app.services.tool_authorization_service import (
    TokenNotEligibleError,
    issue_execution_token,
    validate_and_consume_token,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _request() -> ToolAuthorizationRequest:
    return build_authorization_request(
        correlation_id="corr-1",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/tmp/report.csv",
        arguments={"path": "/tmp/report.csv"},
    )


def _decision(action: PolicyAction) -> PolicyDecision:
    return PolicyDecision(action=action, policy_version="1", reason_codes=[])


# --- issuance eligibility ---


@pytest.mark.parametrize("action", [PolicyAction.ALLOW, PolicyAction.SANDBOX])
def test_issue_execution_token_succeeds_for_eligible_actions(
    sqlite_session: Session, action: PolicyAction
) -> None:
    scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, scope, request=request, decision=_decision(action)
    )
    assert token.consumed_at is None


@pytest.mark.parametrize("action", [PolicyAction.MODIFY, PolicyAction.APPROVAL, PolicyAction.BLOCK])
def test_issue_execution_token_rejects_ineligible_actions(
    sqlite_session: Session, action: PolicyAction
) -> None:
    scope = _scope()
    with pytest.raises(TokenNotEligibleError):
        issue_execution_token(sqlite_session, scope, request=_request(), decision=_decision(action))


# --- the legitimate path ---


def test_a_freshly_issued_token_validates_against_its_own_exact_fields(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, scope, request=request, decision=_decision(PolicyAction.ALLOW)
    )

    ok = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target=request.target,
        arguments_digest=request.arguments_digest,
    )

    assert ok is True


# --- expiry ---


def test_validation_fails_after_expiry(sqlite_session: Session) -> None:
    scope = _scope()
    request = _request()
    issued_at = datetime.now(UTC) - timedelta(seconds=10)
    token = issue_execution_token(
        sqlite_session,
        scope,
        request=request,
        decision=_decision(PolicyAction.ALLOW),
        ttl_seconds=5,
        now=issued_at,
    )

    ok = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target=request.target,
        arguments_digest=request.arguments_digest,
        now=datetime.now(UTC),
    )

    assert ok is False


# --- replay ---


def test_a_second_validation_of_the_same_token_fails(sqlite_session: Session) -> None:
    scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, scope, request=request, decision=_decision(PolicyAction.ALLOW)
    )

    first = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target=request.target,
        arguments_digest=request.arguments_digest,
    )
    second = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target=request.target,
        arguments_digest=request.arguments_digest,
    )

    assert first is True
    assert second is False


# --- tamper ---


def test_validation_fails_when_the_target_does_not_match(sqlite_session: Session) -> None:
    scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, scope, request=request, decision=_decision(PolicyAction.ALLOW)
    )

    ok = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target="/tmp/a-different-file.csv",
        arguments_digest=request.arguments_digest,
    )

    assert ok is False


def test_validation_fails_when_the_argument_digest_does_not_match(sqlite_session: Session) -> None:
    scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, scope, request=request, decision=_decision(PolicyAction.ALLOW)
    )

    ok = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target=request.target,
        arguments_digest="0" * 64,
    )

    assert ok is False


def test_validation_fails_when_the_tool_does_not_match(sqlite_session: Session) -> None:
    scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, scope, request=request, decision=_decision(PolicyAction.ALLOW)
    )

    ok = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=uuid.uuid4(),
        target=request.target,
        arguments_digest=request.arguments_digest,
    )

    assert ok is False


def test_validation_fails_for_a_nonexistent_token(sqlite_session: Session) -> None:
    scope = _scope()
    ok = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/tmp/report.csv",
        arguments_digest="0" * 64,
    )
    assert ok is False


def test_validation_fails_for_a_token_belonging_to_another_organization(
    sqlite_session: Session,
) -> None:
    owner_scope = _scope()
    other_scope = _scope()
    request = _request()
    token = issue_execution_token(
        sqlite_session, owner_scope, request=request, decision=_decision(PolicyAction.ALLOW)
    )

    ok = validate_and_consume_token(
        sqlite_session,
        other_scope,
        token_id=token.id,
        tool_registry_entry_id=request.tool_registry_entry_id,
        target=request.target,
        arguments_digest=request.arguments_digest,
    )

    assert ok is False
