"""AI Detection/Investigation/Assurance API schemas (AG-T073-T080;
ADR-0001's `app/schemas/`).

`FindingRead`/`IncidentRead`/`InvestigationNoteRead`/`AssuranceRunRead`/
`ExportJobRead` are `from_attributes` read schemas over their ORM entity,
the same reason every other module's `*Read` schema needs one. Coverage
scoring (`ControlCoverageScore`, AG-T078) is returned straight from
`app.domain.investigation.coverage_scoring` instead of being re-wrapped
here - it is already a plain pydantic model with no ORM backing, the same
"the UI sees precisely what the domain logic itself produced" reasoning
`PromptRagInspectionResponse` (AG-T045) already established for reusing
domain models directly as response shapes.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import settings
from app.domain.investigation.enums import (
    ExportFormat,
    FindingCategory,
    FindingSeverity,
)
from app.domain.investigation.exports import ExportManifest


class FindingCreateRequest(BaseModel):
    """Records one detector output (AG-T073). Callable by any upstream
    pipeline stage (or, in this batch, a test/manual investigator) - this
    module does not retrofit automatic emission into every other module's
    pipeline, per this batch's own documented scope boundary."""

    model_config = ConfigDict(extra="forbid")

    category: FindingCategory
    severity: FindingSeverity
    confidence: float = Field(ge=0.0, le=1.0)
    title: str = Field(min_length=1, max_length=255)
    summary: str = Field(min_length=1, max_length=2000)
    rule_version: str = Field(min_length=1, max_length=32)
    detail_digest: str = Field(min_length=1, max_length=128)
    reason_codes: list[str] = Field(default_factory=list, max_length=20)
    session_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    correlation_id: str | None = Field(default=None, max_length=128)
    related_decision_action: str | None = Field(default=None, max_length=32)


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    category: str
    severity: str
    confidence: float
    status: str
    title: str
    summary: str
    rule_version: str
    reason_codes: list[str]
    dedup_key: str
    occurrence_count: int
    last_seen_at: datetime
    session_id: uuid.UUID | None
    agent_id: uuid.UUID | None
    correlation_id: str | None
    related_decision_action: str | None


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    session_id: uuid.UUID
    status: str
    severity: str
    finding_ids: list[str]
    opened_at: datetime
    last_event_at: datetime


class InvestigationNoteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    author: str = Field(min_length=1, max_length=255)
    note: str = Field(min_length=1, max_length=4000)


class InvestigationNoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    incident_id: uuid.UUID
    author: str
    note: str


class AssuranceRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    started_at: datetime
    finished_at: datetime
    total_cases: int
    passed_cases: int
    failed_cases: int
    results: list[dict[str, object]]
    corpus_versions: dict[str, str]


class ExportJobCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_type: str = Field(min_length=1, max_length=32)
    format: ExportFormat
    requested_by: str = Field(min_length=1, max_length=255)
    reference_id: uuid.UUID | None = None


class ExportJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    export_type: str
    reference_id: uuid.UUID | None
    format: str
    status: str
    requested_by: str
    content: str | None
    content_encoding: str | None
    #: FR-040's manifest - schema version, record count and SHA-256 of the
    #: exported bytes. Present only once the job has completed.
    manifest: ExportManifest | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None

    @model_validator(mode="after")
    def apply_export_lifetime(self) -> "ExportJobRead":
        if self.finished_at:
            finished = (
                self.finished_at.replace(tzinfo=UTC)
                if self.finished_at.tzinfo is None
                else self.finished_at
            )
            if finished + timedelta(hours=settings.export_retention_hours) <= datetime.now(UTC):
                self.content = None
                self.content_encoding = None
        return self


class CoverageCategoryCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    score: float


class DashboardSummary(BaseModel):
    """Executive/analyst dashboard aggregate (AG-T079) - deliberately
    bounded to data this module and the approval/MCP-trust modules have
    actually persisted; see `investigation_service.get_dashboard_summary`.
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    total_findings: int
    findings_by_status: dict[str, int]
    findings_by_category: dict[str, int]
    findings_by_severity: dict[str, int]
    total_incidents: int
    incidents_by_status: dict[str, int]
    pending_approval_count: int
    mcp_trust_state_counts: dict[str, int]
    overall_coverage_score: float
    coverage_by_category: list[CoverageCategoryCount]


__all__ = [
    "AssuranceRunRead",
    "CoverageCategoryCount",
    "DashboardSummary",
    "ExportJobCreateRequest",
    "ExportJobRead",
    "FindingCreateRequest",
    "FindingRead",
    "IncidentRead",
    "InvestigationNoteCreateRequest",
    "InvestigationNoteRead",
]
