"""FR-040 / §5.4 evidence: exports carry a manifest with a schema version,
a record count and a hash of the exact bytes delivered.

> "Bulk export is asynchronous and includes a manifest, schema version,
> record counts and hashes."

The claim that matters is *verifiability*: a consumer must be able to
re-hash what it received and get the manifest's value back. These tests
compute the digest independently of the production code path rather than
re-calling `sha256_hex`, so a bug in that helper would fail the test instead
of being confirmed by it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.investigation.enums import ExportFormat, FindingCategory, FindingSeverity
from app.domain.investigation.exports import EXPORT_SCHEMA_VERSION
from app.domain.investigation.models import ExportJob
from app.main import app
from app.services import investigation_service

ORG_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def client(sqlite_session: Session) -> Generator[TestClient, None, None]:
    def _get_db_override() -> Generator[Session, None, None]:
        try:
            yield sqlite_session
        except Exception:
            sqlite_session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_db_override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _headers(issue_token: Callable[..., str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(roles=['admin'], organization_id=ORG_ID)}"}


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(uuid.UUID(ORG_ID)))


def _seed_findings(session: Session, count: int) -> None:
    for index in range(count):
        investigation_service.record_finding(
            session,
            _scope(),
            category=FindingCategory.PROMPT_INJECTION,
            severity=FindingSeverity.HIGH,
            title=f"finding-{index}",
            summary="synthetic",
            confidence=0.9,
            rule_version="1",
            # A distinct digest per finding, so dedup treats these as
            # separate conditions rather than repeats of one.
            detail_digest=hashlib.sha256(f"finding-{index}".encode()).hexdigest(),
            reason_codes=["rule:test"],
            session_id=uuid.uuid4(),
        )
    session.flush()


def _run_export(
    session: Session, export_format: ExportFormat, *, export_type: str = "findings"
) -> ExportJob:
    job = investigation_service.create_export_job(
        session,
        _scope(),
        export_type=export_type,
        format=export_format,
        requested_by="tester",
    )
    session.flush()
    completed = investigation_service.process_export_job(session, _scope(), job.id)
    assert completed is not None
    session.flush()
    return completed


@pytest.mark.parametrize("export_format", [ExportFormat.JSON, ExportFormat.CSV, ExportFormat.PDF])
def test_every_format_produces_a_manifest_whose_hash_verifies(
    sqlite_session: Session, export_format: ExportFormat
) -> None:
    _seed_findings(sqlite_session, 3)

    completed = _run_export(sqlite_session, export_format)

    manifest = completed.manifest
    assert manifest is not None, "a completed export must carry a manifest"
    assert manifest["schema_version"] == EXPORT_SCHEMA_VERSION
    assert manifest["record_count"] == 3
    assert manifest["format"] == export_format.value
    assert manifest["organization_id"] == ORG_ID

    # Independently recompute the digest of what a consumer receives.
    assert completed.content is not None
    expected = hashlib.sha256(completed.content.encode("utf-8")).hexdigest()
    assert manifest["content_sha256"] == expected
    assert manifest["content_bytes"] == len(completed.content.encode("utf-8"))


def test_a_pdf_exports_hash_covers_the_delivered_base64_not_the_raw_bytes(
    sqlite_session: Session,
) -> None:
    """The manifest must describe what was actually delivered; a PDF travels
    base64-encoded, so hashing the pre-encoding bytes would be unverifiable
    by the consumer."""
    _seed_findings(sqlite_session, 1)

    completed = _run_export(sqlite_session, ExportFormat.PDF)

    assert completed.content_encoding == "base64"
    assert completed.manifest is not None
    raw_pdf = base64.b64decode(completed.content or "")
    assert raw_pdf.startswith(b"%PDF-1.4")
    assert completed.manifest["content_sha256"] != hashlib.sha256(raw_pdf).hexdigest()
    assert (
        completed.manifest["content_sha256"]
        == hashlib.sha256((completed.content or "").encode("utf-8")).hexdigest()
    )


def test_the_json_export_is_deterministic_across_runs(sqlite_session: Session) -> None:
    """FR-040 says "deterministic machine-readable export". Two exports of
    identical data must produce identical bytes, and therefore an identical
    hash - otherwise the hash proves nothing about the content."""
    _seed_findings(sqlite_session, 2)

    first = _run_export(sqlite_session, ExportFormat.JSON)
    second = _run_export(sqlite_session, ExportFormat.JSON)

    assert first.content == second.content
    assert first.manifest is not None and second.manifest is not None
    assert first.manifest["content_sha256"] == second.manifest["content_sha256"]


def test_the_record_count_tracks_the_data_not_a_constant(sqlite_session: Session) -> None:
    _seed_findings(sqlite_session, 2)
    two = _run_export(sqlite_session, ExportFormat.JSON)
    assert two.manifest is not None and two.manifest["record_count"] == 2

    _seed_findings(sqlite_session, 3)
    five = _run_export(sqlite_session, ExportFormat.JSON)
    assert five.manifest is not None and five.manifest["record_count"] == 5


def test_a_failed_export_carries_no_manifest(sqlite_session: Session) -> None:
    """A manifest attests to delivered content. A job that produced none
    must not carry one claiming otherwise."""
    completed = _run_export(sqlite_session, ExportFormat.JSON, export_type="not-a-real-type")

    assert completed.status == "failed"
    assert completed.manifest is None
    assert completed.error


def test_the_manifest_is_served_over_http(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    _seed_findings(sqlite_session, 1)
    headers = _headers(issue_token)

    created = client.post(
        "/api/v1/investigation/exports",
        json={"export_type": "findings", "format": "json", "requested_by": "tester"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    assert created.json()["manifest"] is None, "a pending export has nothing to attest to yet"

    processed = client.post(f"/api/v1/investigation/exports/{job_id}/process", headers=headers)
    assert processed.status_code == 200, processed.text
    manifest = processed.json()["manifest"]
    assert manifest is not None
    assert manifest["record_count"] == 1

    content = processed.json()["content"]
    assert manifest["content_sha256"] == hashlib.sha256(content.encode("utf-8")).hexdigest()
    # The exported JSON is well-formed and contains the seeded finding.
    assert len(json.loads(content)["rows"]) == 1
