"""AG-T080 evidence (service layer): async-shaped export jobs - the
`PENDING` -> `RUNNING` -> `COMPLETED`/`FAILED` state machine, real content
generation for findings/incidents, and DLP redaction of free-text fields
in the exported report.
"""

from __future__ import annotations

import base64
import json
import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.investigation.enums import (
    ExportFormat,
    ExportStatus,
    FindingCategory,
    FindingSeverity,
)
from app.services.investigation_service import (
    ExportJobNotPendingError,
    create_export_job,
    get_export_job,
    process_export_job,
    record_finding,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _seed_finding(
    session: Session, scope: OrganizationScope, *, title: str = "Leaked secret"
) -> None:
    record_finding(
        session,
        scope,
        category=FindingCategory.OUTPUT_DLP,
        severity=FindingSeverity.HIGH,
        confidence=0.9,
        title=title,
        summary="synthetic secret sk-TEST1234567890ABCDEF1234567890 was found in an output",
        rule_version="1",
        detail_digest="digest-export-1",
    )


def test_a_new_export_job_starts_pending(sqlite_session: Session) -> None:
    scope = _scope()
    job = create_export_job(
        sqlite_session,
        scope,
        export_type="findings",
        format=ExportFormat.JSON,
        requested_by="analyst-1",
    )
    assert job.status == ExportStatus.PENDING.value
    assert job.content is None


def test_processing_a_findings_json_export_completes_and_redacts_leaked_content(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    _seed_finding(sqlite_session, scope)
    job = create_export_job(
        sqlite_session,
        scope,
        export_type="findings",
        format=ExportFormat.JSON,
        requested_by="analyst-1",
    )

    processed = process_export_job(sqlite_session, scope, job.id)
    assert processed is not None
    assert processed.status == ExportStatus.COMPLETED.value
    assert processed.content_encoding == "utf-8"
    assert processed.content is not None

    payload = json.loads(processed.content)
    assert payload["rows"][0]["summary"].count("sk-TEST1234567890ABCDEF1234567890") == 0
    assert "[REDACTED]" in payload["rows"][0]["summary"]


def test_processing_a_findings_csv_export_produces_a_header_and_one_row(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    _seed_finding(sqlite_session, scope)
    job = create_export_job(
        sqlite_session,
        scope,
        export_type="findings",
        format=ExportFormat.CSV,
        requested_by="analyst-1",
    )
    processed = process_export_job(sqlite_session, scope, job.id)
    assert processed is not None
    assert processed.status == ExportStatus.COMPLETED.value
    assert processed.content is not None
    lines = processed.content.strip().splitlines()
    assert len(lines) == 2  # header + one finding
    assert "title" in lines[0]


def test_processing_a_findings_pdf_export_produces_base64_encoded_pdf_bytes(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    _seed_finding(sqlite_session, scope)
    job = create_export_job(
        sqlite_session,
        scope,
        export_type="findings",
        format=ExportFormat.PDF,
        requested_by="analyst-1",
    )
    processed = process_export_job(sqlite_session, scope, job.id)
    assert processed is not None
    assert processed.status == ExportStatus.COMPLETED.value
    assert processed.content_encoding == "base64"
    assert processed.content is not None
    pdf_bytes = base64.b64decode(processed.content)
    assert pdf_bytes.startswith(b"%PDF-1.4")


def test_processing_an_unsupported_export_type_fails_the_job_not_the_call(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    job = create_export_job(
        sqlite_session,
        scope,
        export_type="not-a-real-type",
        format=ExportFormat.JSON,
        requested_by="a",
    )
    processed = process_export_job(sqlite_session, scope, job.id)
    assert processed is not None
    assert processed.status == ExportStatus.FAILED.value
    assert processed.error is not None
    assert processed.content is None


def test_processing_an_already_completed_job_raises(sqlite_session: Session) -> None:
    scope = _scope()
    job = create_export_job(
        sqlite_session, scope, export_type="incidents", format=ExportFormat.JSON, requested_by="a"
    )
    process_export_job(sqlite_session, scope, job.id)
    with pytest.raises(ExportJobNotPendingError):
        process_export_job(sqlite_session, scope, job.id)


def test_processing_a_missing_job_returns_none(sqlite_session: Session) -> None:
    scope = _scope()
    assert process_export_job(sqlite_session, scope, uuid.uuid4()) is None


def test_export_jobs_are_organization_scoped(sqlite_session: Session) -> None:
    scope_a = _scope()
    scope_b = _scope()
    job = create_export_job(
        sqlite_session, scope_a, export_type="incidents", format=ExportFormat.JSON, requested_by="a"
    )
    assert get_export_job(sqlite_session, scope_b, job.id) is None
    assert get_export_job(sqlite_session, scope_a, job.id) is not None
