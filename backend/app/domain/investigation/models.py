"""AI Detection/Investigation/Assurance entities (AG-T073-T080; spec
module 11, ADR-0001).

Five entities:

- `Finding` (AG-T073) - a canonical, deduplicated detector output from any
  upstream module. `dedup_key` (see `app.domain.investigation.dedup`) is
  how `investigation_service.record_finding` recognizes "this is the same
  thing already being tracked" rather than creating a duplicate row every
  time the same underlying condition is observed again; `occurrence_count`/
  `last_seen_at` track repeats of an already-open finding instead.
- `Incident` (AG-T074) - a session-scoped grouping of open/acknowledged
  findings, recomputed (not accumulated) each time
  `investigation_service.sync_incident_for_session` runs.
- `InvestigationNote` (AG-T076) - a free-text analyst note against one
  incident, the "notes" evidence for the investigation workspace.
- `AssuranceRun` (AG-T077) - one execution of the safe-fixture assurance
  suite, with per-category/per-case results frozen at run time.
- `ExportJob` (AG-T080) - an async-shaped export request; see
  `app.domain.investigation.enums.ExportStatus`'s docstring for why it is
  modeled as an explicit state machine rather than run synchronously with
  no status at all.

Every foreign-looking id (`compartment_id`-style references to `Finding`/
`Incident`/`ApprovalRequest`/etc.) is a bare `Uuid`, not a FK - the
standing no-cross-table-FK convention every other module already
follows."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.investigation.enums import (
    ExportFormat,
    ExportStatus,
    FindingCategory,
    FindingSeverity,
    FindingStatus,
    IncidentStatus,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _validate_enum_member(enum_cls: type[StrEnum], field: str, value: str) -> str:
    try:
        enum_cls(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise IdentifierError(f"{field} {value!r} must be one of: {allowed}") from exc
    return value


class Finding(CommonEntityMixin, Base):
    """One canonical, deduplicated finding (AG-T073)."""

    __tablename__ = "findings"

    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FindingStatus.OPEN.value
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(String(2000), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Freeform, e.g. "block"/"approval"/"quarantine" - which upstream policy
    # action (if any) this finding stems from, so a dashboard can count
    # "blocked actions" without re-parsing `reason_codes` (AG-T079).
    related_decision_action: Mapped[str | None] = mapped_column(String(32), nullable=True)

    @validates("category")
    def _validate_category(self, _key: str, value: str) -> str:
        return _validate_enum_member(FindingCategory, "category", value)

    @validates("severity")
    def _validate_severity(self, _key: str, value: str) -> str:
        return _validate_enum_member(FindingSeverity, "severity", value)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        return _validate_enum_member(FindingStatus, "status", value)


class Incident(CommonEntityMixin, Base):
    """One session-scoped grouping of findings (AG-T074)."""

    __tablename__ = "incidents"

    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True, unique=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=IncidentStatus.OPEN.value
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    finding_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_event_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        return _validate_enum_member(IncidentStatus, "status", value)

    @validates("severity")
    def _validate_severity(self, _key: str, value: str) -> str:
        return _validate_enum_member(FindingSeverity, "severity", value)


class InvestigationNote(CommonEntityMixin, Base):
    """One analyst note against an `Incident` (AG-T076)."""

    __tablename__ = "investigation_notes"

    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    author: Mapped[str] = mapped_column(String(255), nullable=False)
    note: Mapped[str] = mapped_column(String(4000), nullable=False)


class AssuranceRun(CommonEntityMixin, Base):
    """One execution of the safe-fixture assurance suite (AG-T077)."""

    __tablename__ = "assurance_runs"

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    total_cases: Mapped[int] = mapped_column(Integer, nullable=False)
    passed_cases: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_cases: Mapped[int] = mapped_column(Integer, nullable=False)
    results: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    corpus_versions: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)


class ExportJob(CommonEntityMixin, Base):
    """One redacted report export (AG-T080). See
    `app.domain.investigation.enums.ExportStatus` for the lifecycle."""

    __tablename__ = "export_jobs"

    export_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    format: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ExportStatus.PENDING.value
    )
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_encoding: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: The FR-040 manifest: schema version, record count and SHA-256 of the
    #: exported bytes. Written once, when the job completes; `None` while
    #: pending and on failure, because there is nothing yet to attest to.
    #: See `app.domain.investigation.exports.ExportManifest`.
    manifest: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @validates("format")
    def _validate_format(self, _key: str, value: str) -> str:
        return _validate_enum_member(ExportFormat, "format", value)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        return _validate_enum_member(ExportStatus, "status", value)


__all__ = [
    "AssuranceRun",
    "ExportJob",
    "Finding",
    "Incident",
    "InvestigationNote",
]
