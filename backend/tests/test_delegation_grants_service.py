"""AG-T048 evidence: grant validation and revocation tests.

Covers `app.services.agent_sessions_service.create_grant`/`revoke_grant`
and the pure `is_grant_usable` predicate - the validity-window edges
(`valid_from` inclusive, `valid_until` exclusive), listing grants for a
session, and idempotent revocation (the same guarantee
`test_agent_sessions_service.test_revoke_session_is_idempotent` already
covers for sessions).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.agent_sessions.enums import GrantStatus
from app.domain.agent_sessions.revocation import is_grant_usable
from app.repositories.agent_sessions_repository import DelegationGrantRepository
from app.services.agent_sessions_service import create_grant, revoke_grant


def _scope(org_id: uuid.UUID | None = None) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org_id or uuid.uuid4()))


def test_create_grant_defaults_to_active_status(sqlite_session: Session) -> None:
    scope = _scope()
    now = datetime.now(UTC)
    grant = create_grant(
        sqlite_session,
        scope,
        session_id=uuid.uuid4(),
        actions=["read_document", "summarize"],
        resources=["fixtures/rag/*"],
        data_classes=["internal"],
        valid_from=now,
        valid_until=now + timedelta(hours=1),
    )

    assert grant.status == GrantStatus.ACTIVE.value
    assert grant.revoked_at is None
    assert grant.actions == ["read_document", "summarize"]


def test_list_for_session_returns_only_that_sessions_grants(sqlite_session: Session) -> None:
    scope = _scope()
    now = datetime.now(UTC)
    session_id = uuid.uuid4()
    other_session_id = uuid.uuid4()

    own_grant = create_grant(
        sqlite_session,
        scope,
        session_id=session_id,
        actions=["read_document"],
        resources=[],
        data_classes=[],
        valid_from=now,
        valid_until=now + timedelta(hours=1),
    )
    create_grant(
        sqlite_session,
        scope,
        session_id=other_session_id,
        actions=["delete_document"],
        resources=[],
        data_classes=[],
        valid_from=now,
        valid_until=now + timedelta(hours=1),
    )

    grants = DelegationGrantRepository(sqlite_session, scope).list_for_session(session_id)

    assert [grant.id for grant in grants] == [own_grant.id]


def test_revoke_grant_is_idempotent(sqlite_session: Session) -> None:
    scope = _scope()
    now = datetime.now(UTC)
    grant = create_grant(
        sqlite_session,
        scope,
        session_id=uuid.uuid4(),
        actions=["read_document"],
        resources=[],
        data_classes=[],
        valid_from=now,
        valid_until=now + timedelta(hours=1),
    )

    first = revoke_grant(sqlite_session, scope, grant.id)
    assert first is not None
    first_revoked_at = first.revoked_at

    second = revoke_grant(sqlite_session, scope, grant.id, now=datetime.now(UTC))

    assert second is not None
    assert second.status == GrantStatus.REVOKED.value
    assert second.revoked_at == first_revoked_at


def test_revoke_grant_returns_none_for_a_nonexistent_grant(sqlite_session: Session) -> None:
    scope = _scope()
    assert revoke_grant(sqlite_session, scope, uuid.uuid4()) is None


def test_is_grant_usable_validity_window_is_from_inclusive_until_exclusive() -> None:
    valid_from = datetime(2026, 1, 1, tzinfo=UTC)
    valid_until = datetime(2026, 1, 2, tzinfo=UTC)

    assert is_grant_usable(GrantStatus.ACTIVE.value, valid_from, valid_until, valid_from) is True
    assert (
        is_grant_usable(
            GrantStatus.ACTIVE.value, valid_from, valid_until, valid_from - timedelta(seconds=1)
        )
        is False
    )
    assert is_grant_usable(GrantStatus.ACTIVE.value, valid_from, valid_until, valid_until) is False
    assert (
        is_grant_usable(
            GrantStatus.ACTIVE.value, valid_from, valid_until, valid_until - timedelta(seconds=1)
        )
        is True
    )


def test_is_grant_usable_is_false_when_revoked_even_within_the_validity_window() -> None:
    valid_from = datetime(2026, 1, 1, tzinfo=UTC)
    valid_until = datetime(2026, 1, 2, tzinfo=UTC)
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)

    assert is_grant_usable(GrantStatus.REVOKED.value, valid_from, valid_until, now) is False
