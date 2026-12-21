"""AG-T049 evidence: scope calculation matrix.

Two layers of coverage:

- A parametrized matrix over `app.domain.agent_sessions.scope.
  calculate_effective_scope`'s pure logic - every combination of the four
  action dimensions being `None`/populated/empty, plus `time_valid` True/
  False - including the fail-closed "all four dimensions None -> empty
  result" case the function's docstring calls out explicitly.
- `effective_scope_for_session` tests that exercise the same fail-closed
  behavior through the real service/DB layer: a session with zero grants
  (or only expired/revoked ones) must yield an empty effective scope even
  when every other dimension is left unconstrained.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.agent_sessions.scope import actions_within_scope, calculate_effective_scope
from app.services.agent_sessions_service import (
    create_grant,
    create_session,
    effective_scope_for_session,
)


def _scope(org_id: uuid.UUID | None = None) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org_id or uuid.uuid4()))


# --- pure function matrix ---


def test_all_four_dimensions_none_is_fail_closed_to_an_empty_scope() -> None:
    result = calculate_effective_scope(
        user_app_actions=None,
        agent_capabilities=None,
        task_scope_actions=None,
        tool_policy_actions=None,
        time_valid=True,
    )
    assert result == frozenset()


def test_time_valid_false_short_circuits_regardless_of_other_dimensions() -> None:
    result = calculate_effective_scope(
        user_app_actions=frozenset({"read", "write"}),
        agent_capabilities=frozenset({"read", "write"}),
        task_scope_actions=frozenset({"read", "write"}),
        tool_policy_actions=frozenset({"read", "write"}),
        time_valid=False,
    )
    assert result == frozenset()


@pytest.mark.parametrize(
    (
        "user_app_actions",
        "agent_capabilities",
        "task_scope_actions",
        "tool_policy_actions",
        "expected",
    ),
    [
        # A single supplied dimension is the whole result.
        (frozenset({"read"}), None, None, None, frozenset({"read"})),
        (None, frozenset({"read"}), None, None, frozenset({"read"})),
        (None, None, frozenset({"read"}), None, frozenset({"read"})),
        (None, None, None, frozenset({"read"}), frozenset({"read"})),
        # Two overlapping dimensions intersect down to the overlap.
        (
            frozenset({"read", "write"}),
            frozenset({"write", "delete"}),
            None,
            None,
            frozenset({"write"}),
        ),
        # Any dimension being an empty set (explicitly supplied, not None)
        # zeroes out the whole intersection.
        (frozenset(), frozenset({"read"}), None, None, frozenset()),
        # All four supplied and overlapping down to one action.
        (
            frozenset({"read", "write", "delete"}),
            frozenset({"read", "write"}),
            frozenset({"read", "summarize"}),
            frozenset({"read", "delete"}),
            frozenset({"read"}),
        ),
    ],
)
def test_effective_scope_matrix(
    user_app_actions: frozenset[str] | None,
    agent_capabilities: frozenset[str] | None,
    task_scope_actions: frozenset[str] | None,
    tool_policy_actions: frozenset[str] | None,
    expected: frozenset[str],
) -> None:
    result = calculate_effective_scope(
        user_app_actions=user_app_actions,
        agent_capabilities=agent_capabilities,
        task_scope_actions=task_scope_actions,
        tool_policy_actions=tool_policy_actions,
        time_valid=True,
    )
    assert result == expected


def test_actions_within_scope() -> None:
    scope_actions = frozenset({"read", "summarize"})
    assert actions_within_scope(["read"], scope_actions) is True
    assert actions_within_scope(["read", "summarize"], scope_actions) is True
    assert actions_within_scope(["delete"], scope_actions) is False
    assert actions_within_scope(["read", "delete"], scope_actions) is False


# --- service-layer fail-closed behavior ---


def test_effective_scope_for_session_is_empty_with_zero_grants(sqlite_session: Session) -> None:
    scope = _scope()
    now = datetime.now(UTC)
    session_row = create_session(
        sqlite_session,
        scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="task",
        purpose="purpose",
        expires_at=now + timedelta(hours=1),
    )

    result = effective_scope_for_session(
        sqlite_session,
        scope,
        session_row.id,
        user_app_actions=frozenset({"read", "write"}),
        agent_capabilities=frozenset({"read", "write"}),
        tool_policy_actions=frozenset({"read", "write"}),
    )

    assert result == frozenset()


def test_effective_scope_for_session_reflects_the_active_grants_union(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    now = datetime.now(UTC)
    session_row = create_session(
        sqlite_session,
        scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="task",
        purpose="purpose",
        expires_at=now + timedelta(hours=1),
    )
    create_grant(
        sqlite_session,
        scope,
        session_id=session_row.id,
        actions=["read"],
        resources=[],
        data_classes=[],
        valid_from=now,
        valid_until=now + timedelta(hours=1),
    )
    create_grant(
        sqlite_session,
        scope,
        session_id=session_row.id,
        actions=["summarize"],
        resources=[],
        data_classes=[],
        valid_from=now,
        valid_until=now + timedelta(hours=1),
    )

    result = effective_scope_for_session(
        sqlite_session,
        scope,
        session_row.id,
        user_app_actions=frozenset({"read", "summarize", "delete"}),
        agent_capabilities=frozenset({"read", "summarize", "delete"}),
        tool_policy_actions=frozenset({"read", "summarize", "delete"}),
    )

    assert result == frozenset({"read", "summarize"})


def test_effective_scope_for_session_ignores_an_expired_grant(sqlite_session: Session) -> None:
    scope = _scope()
    now = datetime.now(UTC)
    session_row = create_session(
        sqlite_session,
        scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="task",
        purpose="purpose",
        expires_at=now + timedelta(hours=1),
    )
    create_grant(
        sqlite_session,
        scope,
        session_id=session_row.id,
        actions=["read"],
        resources=[],
        data_classes=[],
        valid_from=now - timedelta(hours=2),
        valid_until=now - timedelta(hours=1),
    )

    result = effective_scope_for_session(
        sqlite_session,
        scope,
        session_row.id,
        user_app_actions=frozenset({"read"}),
    )

    assert result == frozenset()
