"""Memory/Multi-Agent Security orchestration (AG-T061-T065; ADR-0001's
`app/services/<module>_service.py`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.memory_security.contamination import (
    MemoryContaminationVerdict,
    evaluate_memory_write_contamination,
)
from app.domain.memory_security.content_hash import hash_memory_content
from app.domain.memory_security.enums import MemoryOperation
from app.domain.memory_security.isolation import is_memory_access_authorized
from app.domain.memory_security.models import (
    AgentMessageEvent,
    MemoryCompartment,
    MemoryProvenanceRecord,
)
from app.domain.registry.enums import TrustState
from app.repositories.memory_security_repository import (
    AgentMessageEventRepository,
    MemoryCompartmentRepository,
    MemoryProvenanceRepository,
)


class MemoryAccessDeniedError(PermissionError):
    """Raised when a caller's task cannot access a compartment scoped to a
    different task (AG-T064). Organization isolation is a `None` from the
    repository, handled separately by callers; this is the task-partition
    axis on top of that."""


def create_compartment(
    session: Session,
    scope: OrganizationScope,
    *,
    memory_store_registry_entry_id: uuid.UUID,
    tier: str,
    task_id: str,
    owner: str,
    name: str,
) -> MemoryCompartment:
    repo = MemoryCompartmentRepository(session, scope)
    return repo.add(
        MemoryCompartment(
            memory_store_registry_entry_id=memory_store_registry_entry_id,
            tier=tier,
            task_id=task_id,
            owner=owner,
            name=name,
        )
    )


def get_compartment(
    session: Session, scope: OrganizationScope, compartment_id: uuid.UUID
) -> MemoryCompartment | None:
    return MemoryCompartmentRepository(session, scope).get(compartment_id)


def list_compartments_for_task(
    session: Session, scope: OrganizationScope, task_id: str
) -> list[MemoryCompartment]:
    return MemoryCompartmentRepository(session, scope).list_for_task(task_id)


def access_compartment(
    session: Session,
    scope: OrganizationScope,
    *,
    compartment_id: uuid.UUID,
    requesting_task_id: str,
) -> MemoryCompartment:
    """Fetch a compartment, enforcing AG-T064's cross-task isolation on top
    of the repository's own (already-structural) organization isolation.
    Raises `MemoryAccessDeniedError` for a wrong-task access against a
    non-shared compartment; a cross-organization or nonexistent compartment
    is reported the same way the repository already reports it - as
    "not found", via `LookupError` - never a permission error that would
    confirm the row's existence to a caller outside its organization."""
    compartment = MemoryCompartmentRepository(session, scope).get(compartment_id)
    if compartment is None:
        raise LookupError(f"memory_compartment {compartment_id} not found")
    if not is_memory_access_authorized(
        tier=compartment.tier,
        compartment_task_id=compartment.task_id,
        requesting_task_id=requesting_task_id,
    ):
        raise MemoryAccessDeniedError(
            f"compartment {compartment_id} is scoped to task {compartment.task_id!r}, "
            f"not {requesting_task_id!r}"
        )
    return compartment


def write_memory(
    session: Session,
    scope: OrganizationScope,
    *,
    compartment_id: uuid.UUID,
    requesting_task_id: str,
    agent_id: uuid.UUID,
    session_id: uuid.UUID,
    purpose: str,
    content: str,
    source_trust_state: TrustState,
    has_signature: bool,
    policy_version: str = "1",
) -> tuple[MemoryProvenanceRecord, MemoryContaminationVerdict]:
    """Record one memory write, enforcing task isolation (AG-T064) and
    evaluating AG-T063's contamination rules against it. A quarantined
    write is still recorded (AG-T053's "record the fingerprint change but
    don't lose the audit trail" precedent) - `write_memory` never silently
    drops data, it flags it."""
    compartment = access_compartment(
        session, scope, compartment_id=compartment_id, requesting_task_id=requesting_task_id
    )
    provenance_repo = MemoryProvenanceRepository(session, scope)
    prior = provenance_repo.list_for_compartment(compartment.id)
    conflicts = any(
        record.operation == MemoryOperation.WRITE.value
        and record.agent_id != agent_id
        and record.purpose != purpose
        for record in prior
    )
    verdict = evaluate_memory_write_contamination(
        source_trust_state=source_trust_state,
        has_signature=has_signature,
        conflicts_with_prior_provenance=conflicts,
    )
    record = provenance_repo.add(
        MemoryProvenanceRecord(
            compartment_id=compartment.id,
            operation=MemoryOperation.WRITE.value,
            agent_id=agent_id,
            session_id=session_id,
            purpose=purpose,
            policy_version=policy_version,
            content_digest=hash_memory_content(content),
            quarantined=verdict.quarantined,
            reason_codes=list(verdict.reason_codes),
        )
    )
    return record, verdict


def read_memory(
    session: Session,
    scope: OrganizationScope,
    *,
    compartment_id: uuid.UUID,
    requesting_task_id: str,
    agent_id: uuid.UUID,
    session_id: uuid.UUID,
    purpose: str,
    content: str,
    policy_version: str = "1",
) -> MemoryProvenanceRecord:
    """Record one memory read, enforcing the same task isolation as
    `write_memory`. Reads are not evaluated for contamination - only a
    write introduces new (possibly untrusted) content into a compartment."""
    compartment = access_compartment(
        session, scope, compartment_id=compartment_id, requesting_task_id=requesting_task_id
    )
    return MemoryProvenanceRepository(session, scope).add(
        MemoryProvenanceRecord(
            compartment_id=compartment.id,
            operation=MemoryOperation.READ.value,
            agent_id=agent_id,
            session_id=session_id,
            purpose=purpose,
            policy_version=policy_version,
            content_digest=hash_memory_content(content),
            quarantined=False,
            reason_codes=[],
        )
    )


def record_agent_message(
    session: Session,
    scope: OrganizationScope,
    *,
    sender_agent_id: uuid.UUID,
    receiver_agent_id: uuid.UUID,
    task_id: str,
    session_id: uuid.UUID,
    data_classes: list[str] | None = None,
    sent_at: datetime | None = None,
) -> AgentMessageEvent:
    repo = AgentMessageEventRepository(session, scope)
    event = AgentMessageEvent(
        sender_agent_id=sender_agent_id,
        receiver_agent_id=receiver_agent_id,
        task_id=task_id,
        session_id=session_id,
        data_classes=list(data_classes or []),
    )
    if sent_at is not None:
        event.sent_at = sent_at
    else:
        event.sent_at = datetime.now(UTC)
    return repo.add(event)


def list_messages_for_task(
    session: Session, scope: OrganizationScope, task_id: str
) -> list[AgentMessageEvent]:
    return AgentMessageEventRepository(session, scope).list_for_task(task_id)


def list_messages_for_session(
    session: Session, scope: OrganizationScope, session_id: uuid.UUID
) -> list[AgentMessageEvent]:
    return AgentMessageEventRepository(session, scope).list_for_session(session_id)


__all__ = [
    "MemoryAccessDeniedError",
    "access_compartment",
    "create_compartment",
    "get_compartment",
    "list_compartments_for_task",
    "list_messages_for_session",
    "list_messages_for_task",
    "read_memory",
    "record_agent_message",
    "write_memory",
]
