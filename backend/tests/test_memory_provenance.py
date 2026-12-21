"""AG-T062 evidence: memory read/write provenance tests."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.memory_security.content_hash import hash_memory_content
from app.domain.memory_security.enums import MemoryOperation, MemoryTier
from app.domain.registry.enums import TrustState
from app.services.memory_security_service import create_compartment, read_memory, write_memory


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _compartment_id(
    session: Session, scope: OrganizationScope, task_id: str = "task-1"
) -> uuid.UUID:
    compartment = create_compartment(
        session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHORT_TERM.value,
        task_id=task_id,
        owner="team-agents",
        name="scratchpad",
    )
    return compartment.id


def test_a_write_records_the_correct_content_digest(sqlite_session: Session) -> None:
    scope = _scope()
    compartment_id = _compartment_id(sqlite_session, scope)

    record, _ = write_memory(
        sqlite_session,
        scope,
        compartment_id=compartment_id,
        requesting_task_id="task-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        purpose="note the user's preference",
        content="the user prefers dark mode",
        source_trust_state=TrustState.TRUSTED,
        has_signature=True,
    )

    assert record.operation == MemoryOperation.WRITE.value
    assert record.content_digest == hash_memory_content("the user prefers dark mode")
    assert record.policy_version == "1"


def test_a_read_records_its_own_provenance_row_distinct_from_writes(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    compartment_id = _compartment_id(sqlite_session, scope)
    agent_id = uuid.uuid4()
    session_id = uuid.uuid4()

    write_memory(
        sqlite_session,
        scope,
        compartment_id=compartment_id,
        requesting_task_id="task-1",
        agent_id=agent_id,
        session_id=session_id,
        purpose="store preference",
        content="dark mode",
        source_trust_state=TrustState.TRUSTED,
        has_signature=True,
    )
    read_record = read_memory(
        sqlite_session,
        scope,
        compartment_id=compartment_id,
        requesting_task_id="task-1",
        agent_id=agent_id,
        session_id=session_id,
        purpose="recall preference",
        content="dark mode",
    )

    assert read_record.operation == MemoryOperation.READ.value
    assert read_record.content_digest == hash_memory_content("dark mode")


def test_source_purpose_and_policy_version_are_recorded_verbatim(sqlite_session: Session) -> None:
    scope = _scope()
    compartment_id = _compartment_id(sqlite_session, scope)
    agent_id = uuid.uuid4()

    record, _ = write_memory(
        sqlite_session,
        scope,
        compartment_id=compartment_id,
        requesting_task_id="task-1",
        agent_id=agent_id,
        session_id=uuid.uuid4(),
        purpose="cache the retrieved document summary",
        content="summary text",
        source_trust_state=TrustState.TRUSTED,
        has_signature=True,
        policy_version="2",
    )

    assert record.agent_id == agent_id
    assert record.purpose == "cache the retrieved document summary"
    assert record.policy_version == "2"
