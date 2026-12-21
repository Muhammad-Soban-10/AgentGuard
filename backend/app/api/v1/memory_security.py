"""Memory and multi-agent security API (AG-T061-T065; ADR-0001: thin
routers).

This router is what `KNOWN_LIMITATIONS.md` §4 recorded as missing: the
module's real, tested mechanisms - compartments, provenance-recorded
read/write, contamination verdicts and agent-message tracing - had no HTTP
surface, so nothing outside a Python process could use them and §6.2's
"memory and multi-agent risk view" had no data source.

It also closes the second gap §5 of that document recorded: a denied
cross-task memory access used to raise `MemoryAccessDeniedError` and leave
no trace, so there was no queryable "who tried to reach what and was
refused" history. Every denial here is written to the append-only audit
trail with `AuditResult.DENIED` before the 403 is returned, which is
exactly the record an incident responder needs.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.errors import ERROR_RESPONSES
from app.core.org_scope import OrganizationScope
from app.core.pagination import Page, PageParamsDep, build_page
from app.domain.audit.enums import AuditAction
from app.domain.memory_security.models import MemoryCompartment
from app.repositories.memory_security_repository import (
    AgentMessageEventRepository,
    MemoryCompartmentRepository,
    MemoryProvenanceRepository,
)
from app.schemas.memory_security import (
    AgentMessageCreate,
    AgentMessageRead,
    MemoryCompartmentCreate,
    MemoryCompartmentRead,
    MemoryProvenanceRecordRead,
    MemoryReadRequest,
    MemoryWriteRequest,
    MemoryWriteResponse,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.security.principal import AuthenticatedPrincipal
from app.services import audit_service, memory_security_service
from app.services.memory_security_service import MemoryAccessDeniedError

router = APIRouter(prefix="/memory-security", tags=["memory-security"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
WritePrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.ACTION_EXECUTION))
]
AdminPrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]


def _record_denial(
    db: Session,
    scope: OrganizationScope,
    principal: AuthenticatedPrincipal,
    *,
    compartment_id: uuid.UUID,
    requesting_task_id: str,
    operation: str,
    reason: str,
) -> None:
    """Persist the refusal before raising, so a denied access is queryable
    afterwards rather than existing only as a raised exception.

    Committed in its own transaction: the request is about to fail, and
    `get_db` rolls a failed request back - which would take the audit row
    with it.
    """
    audit_service.record_denial_and_commit(
        db,
        scope,
        principal,
        action=AuditAction.EVIDENCE_ACCESS,
        target_type="memory_compartment",
        target_id=compartment_id,
        reason=reason,
        change_summary={"operation": operation, "requesting_task_id": requesting_task_id},
    )


def _denied(exc: MemoryAccessDeniedError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))


def _not_found(compartment_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"memory_compartment {compartment_id} not found",
    )


# --- compartments -----------------------------------------------------------


@router.get("/compartments", response_model=Page[MemoryCompartmentRead], responses=ERROR_RESPONSES)
def list_compartments(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
    task_id: Annotated[str | None, Query(max_length=255)] = None,
) -> Page[MemoryCompartmentRead]:
    scope = OrganizationScope(context)
    repo = MemoryCompartmentRepository(db, scope)
    if task_id is not None:
        rows = repo.list_for_task(task_id)
        window = rows[params.offset : params.offset + params.limit]
        return build_page(
            [MemoryCompartmentRead.model_validate(row) for row in window], len(rows), params
        )
    page_rows, total = repo.list_page(params)
    return build_page(
        [MemoryCompartmentRead.model_validate(row) for row in page_rows], total, params
    )


@router.post(
    "/compartments",
    response_model=MemoryCompartmentRead,
    status_code=status.HTTP_201_CREATED,
    responses=ERROR_RESPONSES,
)
def create_compartment(
    payload: MemoryCompartmentCreate,
    principal: AdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> MemoryCompartment:
    scope = OrganizationScope(context)
    created = memory_security_service.create_compartment(
        db,
        scope,
        memory_store_registry_entry_id=payload.memory_store_registry_entry_id,
        tier=payload.tier.value,
        task_id=payload.task_id,
        owner=payload.owner,
        name=payload.name,
    )
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.STATE_CHANGE,
        target_type="memory_compartment",
        target_id=created.id,
        reason="memory compartment created",
        change_summary={"tier": payload.tier.value, "task_id": payload.task_id},
    )
    return created


@router.get(
    "/compartments/{compartment_id}/provenance",
    response_model=Page[MemoryProvenanceRecordRead],
    responses=ERROR_RESPONSES,
)
def list_compartment_provenance(
    compartment_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[MemoryProvenanceRecordRead]:
    scope = OrganizationScope(context)
    if MemoryCompartmentRepository(db, scope).get(compartment_id) is None:
        raise _not_found(compartment_id)
    rows = MemoryProvenanceRepository(db, scope).list_for_compartment(compartment_id)
    window = rows[params.offset : params.offset + params.limit]
    return build_page(
        [MemoryProvenanceRecordRead.model_validate(row) for row in window], len(rows), params
    )


# --- guarded read / write ---------------------------------------------------


@router.post("/write", response_model=MemoryWriteResponse, responses=ERROR_RESPONSES)
def write_memory(
    payload: MemoryWriteRequest,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> MemoryWriteResponse:
    scope = OrganizationScope(context)
    try:
        record, verdict = memory_security_service.write_memory(
            db,
            scope,
            compartment_id=payload.compartment_id,
            requesting_task_id=payload.requesting_task_id,
            agent_id=payload.agent_id,
            session_id=payload.session_id,
            purpose=payload.purpose,
            content=payload.content,
            source_trust_state=payload.source_trust_state,
            has_signature=payload.has_signature,
        )
    except MemoryAccessDeniedError as exc:
        _record_denial(
            db,
            scope,
            principal,
            compartment_id=payload.compartment_id,
            requesting_task_id=payload.requesting_task_id,
            operation="write",
            reason=str(exc),
        )
        raise _denied(exc) from exc
    except LookupError as exc:
        raise _not_found(payload.compartment_id) from exc
    return MemoryWriteResponse(
        record=MemoryProvenanceRecordRead.model_validate(record),
        quarantined=verdict.quarantined,
        reason_codes=list(verdict.reason_codes),
    )


@router.post("/read", response_model=MemoryProvenanceRecordRead, responses=ERROR_RESPONSES)
def read_memory(
    payload: MemoryReadRequest,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> MemoryProvenanceRecordRead:
    scope = OrganizationScope(context)
    try:
        record = memory_security_service.read_memory(
            db,
            scope,
            compartment_id=payload.compartment_id,
            requesting_task_id=payload.requesting_task_id,
            agent_id=payload.agent_id,
            session_id=payload.session_id,
            purpose=payload.purpose,
            content=payload.content,
        )
    except MemoryAccessDeniedError as exc:
        _record_denial(
            db,
            scope,
            principal,
            compartment_id=payload.compartment_id,
            requesting_task_id=payload.requesting_task_id,
            operation="read",
            reason=str(exc),
        )
        raise _denied(exc) from exc
    except LookupError as exc:
        raise _not_found(payload.compartment_id) from exc
    return MemoryProvenanceRecordRead.model_validate(record)


# --- agent-to-agent messages ------------------------------------------------


@router.get("/messages", response_model=Page[AgentMessageRead], responses=ERROR_RESPONSES)
def list_agent_messages(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
    task_id: Annotated[str | None, Query(max_length=255)] = None,
    session_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Page[AgentMessageRead]:
    scope = OrganizationScope(context)
    repo = AgentMessageEventRepository(db, scope)
    if task_id is not None:
        rows = repo.list_for_task(task_id)
    elif session_id is not None:
        rows = repo.list_for_session(session_id)
    else:
        page_rows, total = repo.list_page(params)
        return build_page(
            [AgentMessageRead.model_validate(row) for row in page_rows], total, params
        )
    window = rows[params.offset : params.offset + params.limit]
    return build_page([AgentMessageRead.model_validate(row) for row in window], len(rows), params)


@router.post(
    "/messages",
    response_model=AgentMessageRead,
    status_code=status.HTTP_201_CREATED,
    responses=ERROR_RESPONSES,
)
def record_agent_message(
    payload: AgentMessageCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AgentMessageRead:
    event = memory_security_service.record_agent_message(
        db,
        OrganizationScope(context),
        sender_agent_id=payload.sender_agent_id,
        receiver_agent_id=payload.receiver_agent_id,
        task_id=payload.task_id,
        session_id=payload.session_id,
        data_classes=payload.data_classes,
    )
    return AgentMessageRead.model_validate(event)


__all__ = ["router"]
