"""AG-T047 evidence: session creation and expiry tests.

Covers `app.services.agent_sessions_service.create_session`/`get_session`/
`revoke_session` and the pure `is_session_usable` predicate they rely on -
active vs. expired vs. revoked, and organization isolation (the same
"a row in a different organization is treated as not found" guarantee
every other module's repository tests already cover, e.g.
`test_rag_ingestion_service.py`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.agent_sessions.enums import SessionStatus
from app.domain.agent_sessions.revocation import is_session_usable
from app.services.agent_sessions_service import create_session, get_session, revoke_session


def _scope(org_id: uuid.UUID | None = None) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org_id or uuid.uuid4()))


def _future(hours: int = 1) -> datetime:
    return datetime.now(UTC) + timedelta(hours=hours)


def test_create_session_defaults_to_active_status(sqlite_session: Session) -> None:
    scope = _scope()
    session_row = create_session(
        sqlite_session,
        scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="summarize-report",
        purpose="quarterly report summarization",
        expires_at=_future(),
    )

    assert session_row.status == SessionStatus.ACTIVE.value
    assert session_row.revoked_at is None
    assert session_row.id is not None


def test_get_session_returns_none_for_a_session_in_a_different_organization(
    sqlite_session: Session,
) -> None:
    owner_scope = _scope()
    other_scope = _scope()
    session_row = create_session(
        sqlite_session,
        owner_scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="task",
        purpose="purpose",
        expires_at=_future(),
    )

    assert get_session(sqlite_session, other_scope, session_row.id) is None
    assert get_session(sqlite_session, owner_scope, session_row.id) is session_row


def test_revoke_session_sets_status_and_revoked_at(sqlite_session: Session) -> None:
    scope = _scope()
    session_row = create_session(
        sqlite_session,
        scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="task",
        purpose="purpose",
        expires_at=_future(),
    )

    revoked = revoke_session(sqlite_session, scope, session_row.id)

    assert revoked is not None
    assert revoked.status == SessionStatus.REVOKED.value
    assert revoked.revoked_at is not None


def test_revoke_session_is_idempotent(sqlite_session: Session) -> None:
    """A second revoke call must not error or move `revoked_at` forward -
    this is the concrete idempotency guarantee AG-T050's enforcement
    depends on."""
    scope = _scope()
    session_row = create_session(
        sqlite_session,
        scope,
        agent_id=uuid.uuid4(),
        subject="user-1",
        task="task",
        purpose="purpose",
        expires_at=_future(),
    )

    first = revoke_session(sqlite_session, scope, session_row.id)
    assert first is not None
    first_revoked_at = first.revoked_at

    second = revoke_session(sqlite_session, scope, session_row.id, now=datetime.now(UTC))

    assert second is not None
    assert second.status == SessionStatus.REVOKED.value
    assert second.revoked_at == first_revoked_at


def test_revoke_session_returns_none_for_a_nonexistent_session(sqlite_session: Session) -> None:
    scope = _scope()
    assert revoke_session(sqlite_session, scope, uuid.uuid4()) is None


def test_is_session_usable_matrix() -> None:
    now = datetime.now(UTC)
    not_yet_expired = now + timedelta(hours=1)
    already_expired = now - timedelta(hours=1)

    assert is_session_usable(SessionStatus.ACTIVE.value, not_yet_expired, now) is True
    # Active but expired: expiry is a hard gate regardless of status.
    assert is_session_usable(SessionStatus.ACTIVE.value, already_expired, now) is False
    # Revoked but not yet expired: revocation is a hard gate too.
    assert is_session_usable(SessionStatus.REVOKED.value, not_yet_expired, now) is False
    assert is_session_usable(SessionStatus.REVOKED.value, already_expired, now) is False
