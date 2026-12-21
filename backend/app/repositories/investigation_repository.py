"""AI Detection/Investigation/Assurance repositories (AG-T073-T080;
ADR-0001's `app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.core.pagination import PageParams, paginate
from app.domain.investigation.enums import FindingStatus
from app.domain.investigation.models import (
    AssuranceRun,
    ExportJob,
    Finding,
    Incident,
    InvestigationNote,
)
from app.repositories.base import OrganizationScopedRepository

_OPEN_FINDING_STATUSES = {FindingStatus.OPEN.value, FindingStatus.ACKNOWLEDGED.value}


class FindingRepository(OrganizationScopedRepository[Finding]):
    model = Finding

    def page_filtered(
        self,
        params: PageParams,
        *,
        category: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        session_id: uuid.UUID | None = None,
    ) -> tuple[list[Finding], int]:
        """One organization-scoped, optionally filtered page of findings.

        The backing query for §5.4's `/alerts` endpoint group and for the
        "output/data-loss alerts" view (§6.2), which is simply this filtered
        to one category - findings are the single record type for every
        detection, so a DLP alert is not a separate table to keep in sync.
        """
        query = self.scope.query(self.model)
        model = cast(Any, self.model)
        if category is not None:
            query = query.where(model.category == category)
        if severity is not None:
            query = query.where(model.severity == severity)
        if status is not None:
            query = query.where(model.status == status)
        if session_id is not None:
            query = query.where(model.session_id == session_id)
        rows, total = paginate(self.session, query, self.model, params)
        return cast(list[Finding], rows), total

    def get_by_dedup_key(self, dedup_key: str) -> Finding | None:
        """The lookup `investigation_service.record_finding` uses to decide
        "this is a repeat of an already-tracked finding" vs. "this is new" -
        mirrors `ToolRegistryEntryRepository`-style single-field lookups
        used elsewhere (e.g. `get_by_source_record_id`)."""
        query = self.scope.query(self.model).where(cast(Any, self.model).dedup_key == dedup_key)
        return self.session.execute(query).scalars().first()

    def list_open_for_session(self, session_id: uuid.UUID) -> list[Finding]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).session_id == session_id)
            .where(cast(Any, self.model).status.in_(_OPEN_FINDING_STATUSES))
            .order_by(cast(Any, self.model).created_at)
        )
        return list(self.session.execute(query).scalars().all())

    def list_for_session(self, session_id: uuid.UUID) -> list[Finding]:
        """Every finding for a session regardless of status - the session
        timeline (AG-T075) shows the full history, not just what is still
        open."""
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).session_id == session_id)
            .order_by(cast(Any, self.model).created_at)
        )
        return list(self.session.execute(query).scalars().all())


class IncidentRepository(OrganizationScopedRepository[Incident]):
    model = Incident

    def get_by_session(self, session_id: uuid.UUID) -> Incident | None:
        query = self.scope.query(self.model).where(cast(Any, self.model).session_id == session_id)
        return self.session.execute(query).scalars().first()

    def list_all_ordered(self) -> list[Incident]:
        query = self.scope.query(self.model).order_by(cast(Any, self.model).last_event_at.desc())
        return list(self.session.execute(query).scalars().all())


class InvestigationNoteRepository(OrganizationScopedRepository[InvestigationNote]):
    model = InvestigationNote

    def list_for_incident(self, incident_id: uuid.UUID) -> list[InvestigationNote]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).incident_id == incident_id)
            .order_by(cast(Any, self.model).created_at)
        )
        return list(self.session.execute(query).scalars().all())


class AssuranceRunRepository(OrganizationScopedRepository[AssuranceRun]):
    model = AssuranceRun

    def list_all_ordered(self) -> list[AssuranceRun]:
        query = self.scope.query(self.model).order_by(cast(Any, self.model).started_at.desc())
        return list(self.session.execute(query).scalars().all())

    def get_latest(self) -> AssuranceRun | None:
        query = (
            self.scope.query(self.model).order_by(cast(Any, self.model).started_at.desc()).limit(1)
        )
        return self.session.execute(query).scalars().first()


class ExportJobRepository(OrganizationScopedRepository[ExportJob]):
    model = ExportJob


__all__ = [
    "AssuranceRunRepository",
    "ExportJobRepository",
    "FindingRepository",
    "IncidentRepository",
    "InvestigationNoteRepository",
]
