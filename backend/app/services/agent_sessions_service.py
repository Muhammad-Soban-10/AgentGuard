"""Agent Identity/Delegation/Session Manager orchestration (AG-T047-T050;
ADR-0001's `app/services/<module>_service.py`).

`authorize_action` is the single call site AG-T050's evidence is actually
about, and the one any future execution-token issuer (AG-T059, per
ADR-0003) must consult before minting a token: it always re-reads the
session and its grants fresh from the database on every call - there is no
cache, in-memory copy, or long-lived object it trusts instead. That is the
concrete mechanism behind "reject subsequent actions and invalidate
outstanding token requests": a `revoke_session` committed by any other
request, worker, or thread is visible to the very next `authorize_action`
call, because the next call never had a stale copy to begin with.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.agent_sessions.enums import GrantStatus, SessionStatus
from app.domain.agent_sessions.models import AgentSession, DelegationGrant
from app.domain.agent_sessions.revocation import is_grant_usable, is_session_usable
from app.domain.agent_sessions.scope import actions_within_scope, calculate_effective_scope
from app.repositories.agent_sessions_repository import (
    AgentSessionRepository,
    DelegationGrantRepository,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def create_session(
    session: Session,
    scope: OrganizationScope,
    *,
    agent_id: uuid.UUID,
    subject: str,
    task: str,
    purpose: str,
    expires_at: datetime,
) -> AgentSession:
    repo = AgentSessionRepository(session, scope)
    return repo.add(
        AgentSession(
            agent_id=agent_id,
            subject=subject,
            task=task,
            purpose=purpose,
            expires_at=expires_at,
        )
    )


def get_session(
    session: Session, scope: OrganizationScope, session_id: uuid.UUID
) -> AgentSession | None:
    return AgentSessionRepository(session, scope).get(session_id)


def revoke_session(
    session: Session,
    scope: OrganizationScope,
    session_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> AgentSession | None:
    """Revoke a session. Idempotent: revoking an already-revoked session
    is a no-op that returns the (unchanged) row rather than erroring or
    resetting `revoked_at` to a later time - a second revoke call (a
    retried request, two operators acting at once) must never un-revoke
    or otherwise perturb an already-revoked session."""
    repo = AgentSessionRepository(session, scope)
    row = repo.get(session_id)
    if row is None:
        return None
    if row.status == SessionStatus.REVOKED.value:
        return row
    row.status = SessionStatus.REVOKED.value
    row.revoked_at = now or _utcnow()
    return repo.save(row)


def create_grant(
    session: Session,
    scope: OrganizationScope,
    *,
    session_id: uuid.UUID,
    actions: Sequence[str],
    resources: Sequence[str],
    data_classes: Sequence[str],
    valid_from: datetime,
    valid_until: datetime,
) -> DelegationGrant:
    repo = DelegationGrantRepository(session, scope)
    return repo.add(
        DelegationGrant(
            session_id=session_id,
            actions=list(actions),
            resources=list(resources),
            data_classes=list(data_classes),
            valid_from=valid_from,
            valid_until=valid_until,
        )
    )


def revoke_grant(
    session: Session,
    scope: OrganizationScope,
    grant_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> DelegationGrant | None:
    """Revoke one grant. Idempotent for the same reason `revoke_session`
    is: a repeated revoke of an already-revoked grant must be a safe
    no-op."""
    repo = DelegationGrantRepository(session, scope)
    row = repo.get(grant_id)
    if row is None:
        return None
    if row.status == GrantStatus.REVOKED.value:
        return row
    row.status = GrantStatus.REVOKED.value
    row.revoked_at = now or _utcnow()
    return repo.save(row)


def _aggregate_task_scope_actions(
    grants: Iterable[DelegationGrant], *, now: datetime
) -> frozenset[str]:
    """The union of every currently-usable grant's `actions`, for one
    session. Deliberately always a concrete `frozenset` (never `None`),
    even when the union is empty - a session's task-scope dimension is
    always "actively supplied" once grants exist: zero usable grants
    means zero task-scoped actions, not "unconstrained by grants."""
    actions: set[str] = set()
    for grant in grants:
        if is_grant_usable(grant.status, grant.valid_from, grant.valid_until, now):
            actions.update(grant.actions)
    return frozenset(actions)


def effective_scope_for_session(
    session: Session,
    scope: OrganizationScope,
    session_id: uuid.UUID,
    *,
    user_app_actions: frozenset[str] | None = None,
    agent_capabilities: frozenset[str] | None = None,
    tool_policy_actions: frozenset[str] | None = None,
    now: datetime | None = None,
) -> frozenset[str]:
    """Fetch the session and its grants fresh from the database and fold
    them into the effective scope right now (AG-T049). Returns an empty
    scope for a session that no longer exists, exactly like an
    unusable/expired/revoked one - a missing session grants nothing."""
    resolved_now = now or _utcnow()
    row = AgentSessionRepository(session, scope).get(session_id)
    if row is None:
        return frozenset()

    grants = DelegationGrantRepository(session, scope).list_for_session(session_id)
    task_scope_actions = _aggregate_task_scope_actions(grants, now=resolved_now)
    time_valid = is_session_usable(row.status, row.expires_at, resolved_now)

    return calculate_effective_scope(
        user_app_actions=user_app_actions,
        agent_capabilities=agent_capabilities,
        task_scope_actions=task_scope_actions,
        tool_policy_actions=tool_policy_actions,
        time_valid=time_valid,
    )


def authorize_action(
    session: Session,
    scope: OrganizationScope,
    session_id: uuid.UUID,
    actions: Sequence[str],
    *,
    user_app_actions: frozenset[str] | None = None,
    agent_capabilities: frozenset[str] | None = None,
    tool_policy_actions: frozenset[str] | None = None,
    now: datetime | None = None,
) -> bool:
    """The single authorization call site (AG-T050): always recomputes
    `effective_scope_for_session` from a fresh database read - see module
    docstring - then checks every requested action against it. Returns
    `False` for an empty `actions` request only in the trivial sense that
    `all()` over an empty iterable is `True`; callers are expected to
    always pass at least one action."""
    effective_scope = effective_scope_for_session(
        session,
        scope,
        session_id,
        user_app_actions=user_app_actions,
        agent_capabilities=agent_capabilities,
        tool_policy_actions=tool_policy_actions,
        now=now,
    )
    return actions_within_scope(actions, effective_scope)


__all__ = [
    "authorize_action",
    "create_grant",
    "create_session",
    "effective_scope_for_session",
    "get_session",
    "revoke_grant",
    "revoke_session",
]
