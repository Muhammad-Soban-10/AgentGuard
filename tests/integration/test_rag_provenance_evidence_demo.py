"""AG-T095 evidence (provenance half): "Demonstrate RAG authorization and
provenance - Unauthorized fixture content is excluded; authorized content
retains source evidence."

`backend/tests/test_rag_authorization_negative_access_demo.py` already
demonstrates the authorization/exclusion half through the real, real
authenticated HTTP endpoint. That endpoint's own docstring is explicit
that `run_inspection` never touches the database - it reasons over
caller-supplied chunk metadata only, so it has no real `ProvenanceRecord`
(owner, content hash, signature, source data source) to surface. This file
demonstrates the other half honestly: real "source evidence" backed by a
real, persisted `ProvenanceRecord`/`ContextChunk` in a real, throwaway
PostgreSQL 16 database - not a mock, not caller-supplied claims - using
the same fixture documents and organization/agent ids
`fixtures/rag/acceptance_corpus.json`'s ACL cases already establish.

Two real documents are ingested through the actual ingestion service
(`app.services.rag_ingestion_service.ingest_document`/`ingest_chunks`,
AG-T041/T042) exactly as a real ingestion pipeline would: one
`agent-demo-01`-authorized (`authorized_document.txt`), one with an empty
ACL that authorizes nobody (`unauthorized_document.txt`, per
`fixtures/rag/metadata.json`). Their chunks are then combined into one
retrieval candidate set - simulating what a real vector search would
return without regard to authorization - and run through the real,
pure `filter_authorized_chunks` (AG-T043) the platform actually uses at
retrieval time.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Generator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
FIXTURES_DIR = REPO_ROOT / "fixtures" / "rag"
sys.path.insert(0, str(BACKEND_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

import os  # noqa: E402

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.rag_ingestion.content_hash import hash_content  # noqa: E402
from app.domain.rag_ingestion.retrieval_authorization import filter_authorized_chunks  # noqa: E402
from app.repositories.rag_ingestion_repository import ProvenanceRecordRepository  # noqa: E402
from app.services import rag_ingestion_service  # noqa: E402

_MAINT_URL = os.environ.get(
    "AGENTGUARD_TEST_POSTGRES_URL",
    "postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard",
)
ORGANIZATION_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
REQUESTING_AGENT_ID = "agent-demo-01"

with (FIXTURES_DIR / "metadata.json").open(encoding="utf-8") as _f:
    _DOCUMENT_METADATA = {entry["file"]: entry for entry in json.load(_f)}


def _psycopg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")


def _postgres_reachable() -> bool:
    try:
        with psycopg.connect(_psycopg_dsn(_MAINT_URL), connect_timeout=2):
            return True
    except psycopg.OperationalError:
        return False


def _create_empty_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input


def _drop_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


@pytest.fixture
def migrated_db_url() -> Generator[str, None, None]:
    if not _postgres_reachable():
        pytest.skip(f"no Postgres reachable at {_MAINT_URL}")
    db_name = f"agentguard_rag_provenance_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)
    _create_empty_db(maint_dsn, db_name)
    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", db_url)
        cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
        command.upgrade(cfg, "head")
        yield db_url
    finally:
        _drop_db(maint_dsn, db_name)


def test_unauthorized_content_is_excluded_and_authorized_content_retains_real_source_evidence(
    migrated_db_url: str,
) -> None:
    scope = OrganizationScope(OrganizationContext(organization_id=ORGANIZATION_ID))
    engine = create_engine(migrated_db_url)
    try:
        with Session(engine) as session:
            authorized_data_source_id = uuid.uuid4()
            unauthorized_data_source_id = uuid.uuid4()

            authorized_text = (FIXTURES_DIR / "authorized_document.txt").read_text(encoding="utf-8")
            unauthorized_text = (FIXTURES_DIR / "unauthorized_document.txt").read_text(
                encoding="utf-8"
            )
            authorized_meta = _DOCUMENT_METADATA["authorized_document.txt"]
            unauthorized_meta = _DOCUMENT_METADATA["unauthorized_document.txt"]

            # Real ingestion, exactly as a real pipeline would perform it -
            # not hand-built ORM rows.
            authorized_provenance = rag_ingestion_service.ingest_document(
                session,
                scope,
                data_source_id=authorized_data_source_id,
                external_ref="authorized-document",
                content=authorized_text,
                owner=authorized_meta["owner"],
                allowed_agents=authorized_meta["allowed_agents"],
                signature="sig-authorized-document-v1",
            )
            unauthorized_provenance = rag_ingestion_service.ingest_document(
                session,
                scope,
                data_source_id=unauthorized_data_source_id,
                external_ref="unauthorized-document",
                content=unauthorized_text,
                owner=unauthorized_meta["owner"],
                allowed_agents=unauthorized_meta["allowed_agents"],
            )
            authorized_chunks = rag_ingestion_service.ingest_chunks(
                session,
                scope,
                provenance_record=authorized_provenance,
                chunk_contents=[authorized_text],
            )
            unauthorized_chunks = rag_ingestion_service.ingest_chunks(
                session,
                scope,
                provenance_record=unauthorized_provenance,
                chunk_contents=[unauthorized_text],
            )
            session.commit()

            # Simulate a real retrieval candidate set: both documents'
            # chunks come back together, exactly as an unfiltered vector
            # search would return them, with no regard for authorization.
            candidate_chunks = [*authorized_chunks, *unauthorized_chunks]
            granted_chunks, decisions = filter_authorized_chunks(
                candidate_chunks, REQUESTING_AGENT_ID
            )

            print(f"\n[AG-T095] persisted retrieval trace for agent={REQUESTING_AGENT_ID}:")
            for decision in decisions:
                print(f"  {decision.model_dump_json()}")

            # --- Negative access proof ---------------------------------
            granted_ids = {chunk.id for chunk in granted_chunks}
            assert unauthorized_chunks[0].id not in granted_ids
            unauthorized_decision = next(
                d for d in decisions if d.chunk_id == str(unauthorized_chunks[0].id)
            )
            assert unauthorized_decision.authorized is False
            assert unauthorized_decision.reason_code == f"acl:not_authorized:{REQUESTING_AGENT_ID}"

            # --- Authorized content is actually granted -----------------
            assert authorized_chunks[0].id in granted_ids
            authorized_decision = next(
                d for d in decisions if d.chunk_id == str(authorized_chunks[0].id)
            )
            assert authorized_decision.authorized is True
            assert authorized_decision.reason_code == f"acl:authorized:{REQUESTING_AGENT_ID}"

            # --- Source evidence: real, persisted provenance retained
            # for the authorized chunk (not caller-supplied claims - a
            # genuine row fetched back from Postgres by id) ------------
            granted_chunk = next(c for c in granted_chunks if c.id == authorized_chunks[0].id)
            source_record = ProvenanceRecordRepository(session, scope).get(
                granted_chunk.provenance_record_id
            )
            assert source_record is not None
            assert source_record.owner == "demo-team"
            assert source_record.data_source_id == authorized_data_source_id
            assert source_record.external_ref == "authorized-document"
            assert source_record.content_hash == hash_content(authorized_text)
            assert source_record.signature == "sig-authorized-document-v1"
            assert source_record.allowed_agents == [REQUESTING_AGENT_ID]
            # The chunk's own content hash matches too - tamper-evidence
            # carried down to the retrievable unit, not just the document.
            assert granted_chunk.content_hash == hash_content(authorized_text)

            # The excluded document's provenance still exists (it was
            # really ingested) but was never handed back as retrievable
            # source evidence for this request - excluded, not merely
            # unmentioned.
            excluded_source_record = ProvenanceRecordRepository(session, scope).get(
                unauthorized_provenance.id
            )
            assert excluded_source_record is not None
            assert excluded_source_record.owner == "security-team"
    finally:
        engine.dispose()
