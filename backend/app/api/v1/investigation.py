"""AI Detection/Investigation/Assurance API routes (AG-T073-T080;
ADR-0001: routers stay thin, one service-method call per endpoint).

Every endpoint here - reads and lifecycle-transition writes alike
(acknowledging/resolving findings, adding notes, running the assurance
suite, generating exports) - is gated on `Permission.READ`, not
`Permission.APPROVAL`/`POLICY_EDIT`/etc. This is a documented judgment
call, the same footing as `approval.py`'s own: `app/security/
permissions.py`'s own docstring describes the `analyst` role as
"investigates alerts/events; explicitly no policy edits or approvals",
and `analyst` holds only `Permission.READ` in the role matrix - none of
the other four permission categories semantically fit investigation
work, which is read/annotate/assure, never a policy edit, an approval
decision, connector administration, or an action execution.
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
from app.domain.investigation.coverage_scoring import ControlCoverageScore
from app.domain.investigation.enums import FindingCategory, FindingSeverity, FindingStatus
from app.domain.investigation.models import (
    AssuranceRun,
    ExportJob,
    Finding,
    Incident,
    InvestigationNote,
)
from app.schemas.investigation import (
    AssuranceRunRead,
    DashboardSummary,
    ExportJobCreateRequest,
    ExportJobRead,
    FindingCreateRequest,
    FindingRead,
    IncidentRead,
    InvestigationNoteCreateRequest,
    InvestigationNoteRead,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import investigation_service
from app.services.investigation_service import ExportJobNotPendingError

router = APIRouter(prefix="/investigation", tags=["investigation"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]


def _not_found(kind: str, entity_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{kind} {entity_id} not found"
    )


@router.get("/findings", response_model=Page[FindingRead], responses=ERROR_RESPONSES)
def list_findings(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
    category: Annotated[FindingCategory | None, Query()] = None,
    severity: Annotated[FindingSeverity | None, Query()] = None,
    finding_status: Annotated[FindingStatus | None, Query(alias="status")] = None,
    session_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Page[FindingRead]:
    """§5.4's `/alerts` endpoint group. Filtered to one category, this is also
    the data source for §6.2's output/data-loss view - a DLP detection is a
    finding, not a separate record type."""
    rows, total = investigation_service.page_findings(
        db,
        OrganizationScope(context),
        params,
        category=category,
        severity=severity,
        status=finding_status,
        session_id=session_id,
    )
    return build_page([FindingRead.model_validate(row) for row in rows], total, params)


@router.post("/findings", response_model=FindingRead, status_code=status.HTTP_201_CREATED)
def create_finding(
    payload: FindingCreateRequest,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> Finding:
    return investigation_service.record_finding(
        db,
        OrganizationScope(context),
        category=payload.category,
        severity=payload.severity,
        confidence=payload.confidence,
        title=payload.title,
        summary=payload.summary,
        rule_version=payload.rule_version,
        detail_digest=payload.detail_digest,
        reason_codes=payload.reason_codes,
        session_id=payload.session_id,
        agent_id=payload.agent_id,
        correlation_id=payload.correlation_id,
        related_decision_action=payload.related_decision_action,
    )


@router.get("/findings/{finding_id}", response_model=FindingRead)
def get_finding(
    finding_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> Finding:
    row = investigation_service.get_finding(db, OrganizationScope(context), finding_id)
    if row is None:
        raise _not_found("finding", finding_id)
    return row


@router.post("/findings/{finding_id}/acknowledge", response_model=FindingRead)
def acknowledge_finding(
    finding_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> Finding:
    row = investigation_service.acknowledge_finding(db, OrganizationScope(context), finding_id)
    if row is None:
        raise _not_found("finding", finding_id)
    return row


@router.post("/findings/{finding_id}/resolve", response_model=FindingRead)
def resolve_finding(
    finding_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> Finding:
    row = investigation_service.resolve_finding(db, OrganizationScope(context), finding_id)
    if row is None:
        raise _not_found("finding", finding_id)
    return row


@router.post("/findings/{finding_id}/false-positive", response_model=FindingRead)
def mark_finding_false_positive(
    finding_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> Finding:
    row = investigation_service.mark_false_positive(db, OrganizationScope(context), finding_id)
    if row is None:
        raise _not_found("finding", finding_id)
    return row


@router.get("/sessions/{session_id}/timeline", response_model=list[FindingRead])
def get_session_timeline(
    session_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[Finding]:
    return investigation_service.get_session_timeline(db, OrganizationScope(context), session_id)


@router.post("/sessions/{session_id}/incident/sync", response_model=IncidentRead)
def sync_incident_for_session(
    session_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> Incident:
    row = investigation_service.sync_incident_for_session(
        db, OrganizationScope(context), session_id
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session {session_id} has no open findings and no existing incident",
        )
    return row


@router.get("/incidents", response_model=list[IncidentRead])
def list_incidents(
    _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[Incident]:
    return investigation_service.list_incidents(db, OrganizationScope(context))


@router.get("/incidents/{incident_id}", response_model=IncidentRead)
def get_incident(
    incident_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> Incident:
    row = investigation_service.get_incident(db, OrganizationScope(context), incident_id)
    if row is None:
        raise _not_found("incident", incident_id)
    return row


@router.post(
    "/incidents/{incident_id}/notes",
    response_model=InvestigationNoteRead,
    status_code=status.HTTP_201_CREATED,
)
def add_note(
    incident_id: uuid.UUID,
    payload: InvestigationNoteCreateRequest,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> InvestigationNote:
    return investigation_service.add_note(
        db, OrganizationScope(context), incident_id, author=payload.author, note=payload.note
    )


@router.get("/incidents/{incident_id}/notes", response_model=list[InvestigationNoteRead])
def list_notes(
    incident_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[InvestigationNote]:
    return investigation_service.list_notes(db, OrganizationScope(context), incident_id)


@router.post("/assurance/run", response_model=AssuranceRunRead, status_code=status.HTTP_201_CREATED)
def run_assurance_suite(
    _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> AssuranceRun:
    return investigation_service.run_assurance_suite(db, OrganizationScope(context))


@router.get("/assurance/runs", response_model=list[AssuranceRunRead])
def list_assurance_runs(
    _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[AssuranceRun]:
    return investigation_service.list_assurance_runs(db, OrganizationScope(context))


@router.get("/coverage", response_model=ControlCoverageScore)
def get_coverage(
    _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> ControlCoverageScore:
    return investigation_service.compute_current_coverage(db, OrganizationScope(context))


@router.get("/dashboard", response_model=DashboardSummary)
def get_dashboard(
    _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> DashboardSummary:
    return investigation_service.get_dashboard_summary(db, OrganizationScope(context))


@router.post("/exports", response_model=ExportJobRead, status_code=status.HTTP_201_CREATED)
def create_export(
    payload: ExportJobCreateRequest,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ExportJob:
    return investigation_service.create_export_job(
        db,
        OrganizationScope(context),
        export_type=payload.export_type,
        format=payload.format,
        requested_by=payload.requested_by,
        reference_id=payload.reference_id,
    )


@router.get("/exports", response_model=list[ExportJobRead])
def list_exports(
    _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[ExportJob]:
    return investigation_service.list_export_jobs(db, OrganizationScope(context))


@router.get("/exports/{export_job_id}", response_model=ExportJobRead)
def get_export(
    export_job_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ExportJob:
    row = investigation_service.get_export_job(db, OrganizationScope(context), export_job_id)
    if row is None:
        raise _not_found("export_job", export_job_id)
    return row


@router.post("/exports/{export_job_id}/process", response_model=ExportJobRead)
def process_export(
    export_job_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ExportJob:
    try:
        row = investigation_service.process_export_job(
            db, OrganizationScope(context), export_job_id
        )
    except ExportJobNotPendingError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if row is None:
        raise _not_found("export_job", export_job_id)
    return row


__all__ = ["router"]
