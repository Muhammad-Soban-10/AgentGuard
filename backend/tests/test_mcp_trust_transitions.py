"""AG-T051 evidence: trust-state transition tests.

`app.domain.mcp_trust.transitions` is a pure state machine over
`app.domain.registry.enums.TrustState`; `app.services.mcp_trust_service.
transition_mcp_server_trust` is the integration point that gates AG-T017's
existing `update_mcp_server_registry_entry` behind it. Both are covered
here: the pure matrix (every legal/illegal move) and the service-level
guarantee that an illegal move never reaches the audit trail.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.mcp_trust.transitions import (
    IllegalTrustTransition,
    is_transition_allowed,
    validate_transition,
)
from app.domain.registry.enums import McpTransport, TrustState
from app.domain.registry.models import McpServerRegistryEntry
from app.repositories.registry_repository import McpServerRegistryRepository
from app.services import registry_service
from app.services.mcp_trust_service import transition_mcp_server_trust


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _server(
    session: Session, scope: OrganizationScope, trust_state: TrustState
) -> McpServerRegistryEntry:
    return McpServerRegistryRepository(session, scope).add(
        McpServerRegistryEntry(
            name="Internal Tools Server",
            endpoint_reference="https://mcp.internal.example.test",
            transport=McpTransport.HTTP.value,
            owner="team-a@example.test",
            trust_state=trust_state.value,
        )
    )


# --- pure state machine matrix ---


@pytest.mark.parametrize(
    ("current", "target", "expected"),
    [
        (TrustState.UNTRUSTED, TrustState.TRUSTED, True),  # approve
        (TrustState.UNTRUSTED, TrustState.REVOKED, True),
        (TrustState.UNTRUSTED, TrustState.RESTRICTED, False),  # never approved yet
        (TrustState.UNTRUSTED, TrustState.PROVISIONAL, False),
        (TrustState.TRUSTED, TrustState.RESTRICTED, True),  # degrade
        (TrustState.TRUSTED, TrustState.PROVISIONAL, True),  # quarantine
        (TrustState.TRUSTED, TrustState.REVOKED, True),
        (TrustState.TRUSTED, TrustState.UNTRUSTED, False),  # cannot un-approve
        (TrustState.RESTRICTED, TrustState.TRUSTED, True),  # remediated
        (TrustState.RESTRICTED, TrustState.PROVISIONAL, True),
        (TrustState.RESTRICTED, TrustState.REVOKED, True),
        (TrustState.PROVISIONAL, TrustState.TRUSTED, True),  # cleared
        (TrustState.PROVISIONAL, TrustState.RESTRICTED, True),
        (TrustState.PROVISIONAL, TrustState.REVOKED, True),
        (TrustState.REVOKED, TrustState.TRUSTED, False),  # terminal
        (TrustState.REVOKED, TrustState.RESTRICTED, False),
        (TrustState.REVOKED, TrustState.PROVISIONAL, False),
        (TrustState.REVOKED, TrustState.UNTRUSTED, False),
    ],
)
def test_is_transition_allowed_matrix(
    current: TrustState, target: TrustState, expected: bool
) -> None:
    assert is_transition_allowed(current, target) is expected


@pytest.mark.parametrize("state", list(TrustState))
def test_same_state_transition_is_always_allowed(state: TrustState) -> None:
    assert is_transition_allowed(state, state) is True
    validate_transition(state, state)  # must not raise


def test_validate_transition_raises_for_an_illegal_move() -> None:
    with pytest.raises(IllegalTrustTransition):
        validate_transition(TrustState.REVOKED, TrustState.TRUSTED)


# --- service-level integration ---


def test_transition_mcp_server_trust_applies_a_legal_move_and_records_history(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    server = _server(sqlite_session, scope, TrustState.UNTRUSTED)
    sqlite_session.commit()

    transition_mcp_server_trust(
        sqlite_session,
        scope,
        server,
        TrustState.TRUSTED,
        changed_by="security-team@example.test",
    )
    sqlite_session.commit()

    assert server.trust_state == TrustState.TRUSTED.value
    history = registry_service.mcp_server_change_history(sqlite_session, scope, server.id)
    assert len(history) == 1
    assert history[0].field == "trust_state"
    assert history[0].old_value == TrustState.UNTRUSTED.value
    assert history[0].new_value == TrustState.TRUSTED.value
    assert history[0].changed_by == "security-team@example.test"


def test_transition_mcp_server_trust_rejects_an_illegal_move_and_records_nothing(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    server = _server(sqlite_session, scope, TrustState.REVOKED)
    sqlite_session.commit()

    with pytest.raises(IllegalTrustTransition):
        transition_mcp_server_trust(
            sqlite_session,
            scope,
            server,
            TrustState.TRUSTED,
            changed_by="security-team@example.test",
        )

    assert server.trust_state == TrustState.REVOKED.value
    history = registry_service.mcp_server_change_history(sqlite_session, scope, server.id)
    assert history == []
