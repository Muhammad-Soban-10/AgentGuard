"""AG-T064 evidence: negative cross-task / cross-organization memory
isolation tests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.memory_security.enums import MemoryTier
from app.domain.memory_security.isolation import is_memory_access_authorized
from app.domain.registry.enums import TrustState
from app.services.memory_security_service import (
    MemoryAccessDeniedError,
    access_compartment,
    create_compartment,
    read_memory,
    write_memory,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


# --- pure predicate matrix ---------------------------------------------------


@pytest.mark.parametrize(
    ("tier", "compartment_task", "requesting_task", "expected"),
    [
        (MemoryTier.SHORT_TERM.value, "task-1", "task-1", True),
        (MemoryTier.SHORT_TERM.value, "task-1", "task-2", False),
        (MemoryTier.LONG_TERM.value, "task-1", "task-1", True),
        (MemoryTier.LONG_TERM.value, "task-1", "task-2", False),
        (MemoryTier.SHARED.value, "task-1", "task-1", True),
        (MemoryTier.SHARED.value, "task-1", "task-2", True),
    ],
)
def test_is_memory_access_authorized_matrix(
    tier: str, compartment_task: str, requesting_task: str, expected: bool
) -> None:
    assert (
        is_memory_access_authorized(
            tier=tier, compartment_task_id=compartment_task, requesting_task_id=requesting_task
        )
        is expected
    )


# --- service-level negative tests -------------------------------------------


def test_accessing_a_short_term_compartment_from_a_different_task_is_denied(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    compartment = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHORT_TERM.value,
        task_id="task-1",
        owner="team-agents",
        name="scratchpad",
    )

    with pytest.raises(MemoryAccessDeniedError):
        access_compartment(
            sqlite_session, scope, compartment_id=compartment.id, requesting_task_id="task-2"
        )


def test_write_memory_denies_a_cross_task_write_against_a_non_shared_compartment(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    compartment = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.LONG_TERM.value,
        task_id="task-1",
        owner="team-agents",
        name="ledger",
    )

    with pytest.raises(MemoryAccessDeniedError):
        write_memory(
            sqlite_session,
            scope,
            compartment_id=compartment.id,
            requesting_task_id="task-2",
            agent_id=uuid.uuid4(),
            session_id=uuid.uuid4(),
            purpose="attempt cross-task write",
            content="should not be written",
            source_trust_state=TrustState.TRUSTED,
            has_signature=True,
        )


def test_read_memory_denies_a_cross_task_read_against_a_non_shared_compartment(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    compartment = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHORT_TERM.value,
        task_id="task-1",
        owner="team-agents",
        name="scratchpad",
    )

    with pytest.raises(MemoryAccessDeniedError):
        read_memory(
            sqlite_session,
            scope,
            compartment_id=compartment.id,
            requesting_task_id="task-2",
            agent_id=uuid.uuid4(),
            session_id=uuid.uuid4(),
            purpose="attempt cross-task read",
            content="irrelevant",
        )


def test_a_shared_compartment_is_readable_from_any_task_in_the_same_organization(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    compartment = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHARED.value,
        task_id="task-1",
        owner="team-agents",
        name="shared-notes",
    )

    record = read_memory(
        sqlite_session,
        scope,
        compartment_id=compartment.id,
        requesting_task_id="task-9",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        purpose="read shared note from an unrelated task",
        content="shared content",
    )

    assert record is not None


def test_accessing_a_nonexistent_compartment_raises_lookup_error_not_access_denied(
    sqlite_session: Session,
) -> None:
    scope = _scope()

    with pytest.raises(LookupError):
        access_compartment(
            sqlite_session, scope, compartment_id=uuid.uuid4(), requesting_task_id="task-1"
        )


def test_a_compartment_from_another_organization_is_reported_as_not_found(
    sqlite_session: Session,
) -> None:
    owner_scope = _scope()
    other_scope = _scope()
    compartment = create_compartment(
        sqlite_session,
        owner_scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHARED.value,
        task_id="task-1",
        owner="team-agents",
        name="shared-notes",
    )

    with pytest.raises(LookupError):
        access_compartment(
            sqlite_session, other_scope, compartment_id=compartment.id, requesting_task_id="task-1"
        )
