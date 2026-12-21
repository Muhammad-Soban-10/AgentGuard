"""AG-T041 evidence: provenance verification tests.
AG-T042 evidence: cross-user retrieval-negative tests (ACL is preserved
from document to chunk, so an agent excluded at the document level is
also excluded at the chunk level - no ACL is lost in between).

Uses the real, pre-existing RAG fixtures (`fixtures/rag/*.txt` +
`metadata.json`) as the actual evidence, not synthetic inspiration -
same pattern AG-T037's `test_injection_detection.py` established.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.rag_ingestion.content_hash import hash_content
from app.services.rag_ingestion_service import (
    get_provenance_record,
    ingest_chunks,
    ingest_document,
    list_chunks_for_document,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "rag"

with (FIXTURES_DIR / "metadata.json").open(encoding="utf-8") as _f:
    _FIXTURE_METADATA = {entry["file"]: entry for entry in json.load(_f)}


def _scope(org_id: uuid.UUID | None = None) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org_id or uuid.uuid4()))


def _ingest_fixture(session: Session, scope: OrganizationScope, filename: str) -> tuple[str, dict]:
    content = (FIXTURES_DIR / filename).read_text(encoding="utf-8")
    metadata = _FIXTURE_METADATA[filename]
    return content, metadata


# --- AG-T041: provenance verification ---


def test_ingesting_the_authorized_fixture_records_a_matching_content_hash(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    content, metadata = _ingest_fixture(sqlite_session, scope, "authorized_document.txt")
    data_source_id = uuid.uuid4()

    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=data_source_id,
        external_ref="authorized_document.txt",
        content=content,
        owner=metadata["owner"],
        allowed_agents=metadata["allowed_agents"],
    )

    assert record.content_hash == hash_content(content)
    assert record.owner == "demo-team"
    assert record.allowed_agents == ["agent-demo-01"]
    assert record.signature is None
    assert record.data_source_id == data_source_id


def test_provenance_hash_changes_if_the_underlying_content_changes(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    data_source_id = uuid.uuid4()
    original = ingest_document(
        sqlite_session,
        scope,
        data_source_id=data_source_id,
        external_ref="doc.txt",
        content="version one",
        owner="team-a",
        allowed_agents=["agent-1"],
    )
    original_hash = original.content_hash

    tampered = ingest_document(
        sqlite_session,
        scope,
        data_source_id=data_source_id,
        external_ref="doc.txt",
        content="version two - this content has changed",
        owner="team-a",
        allowed_agents=["agent-1"],
    )

    # `ingest_document` updates the existing row in place (idempotent on
    # the natural key), so `original` and `tampered` are literally the
    # same ORM instance - the hash captured *before* the second call is
    # what proves the content actually changed the digest.
    assert original_hash != tampered.content_hash
    assert tampered.content_hash == hash_content("version two - this content has changed")


def test_a_signed_document_carries_its_signature_through_ingestion(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref="signed.txt",
        content="signed content",
        owner="team-a",
        allowed_agents=["agent-1"],
        signature="ed25519:deadbeef",
    )
    assert record.signature == "ed25519:deadbeef"


def test_re_ingesting_the_same_document_is_idempotent_not_duplicating(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    data_source_id = uuid.uuid4()

    first = ingest_document(
        sqlite_session,
        scope,
        data_source_id=data_source_id,
        external_ref="doc.txt",
        content="hello",
        owner="team-a",
        allowed_agents=["agent-1"],
    )
    second = ingest_document(
        sqlite_session,
        scope,
        data_source_id=data_source_id,
        external_ref="doc.txt",
        content="hello world",
        owner="team-a",
        allowed_agents=["agent-1"],
    )

    assert first.id == second.id  # same row, updated in place
    fetched = get_provenance_record(sqlite_session, scope, first.id)
    assert fetched is not None
    assert fetched.content_hash == hash_content("hello world")
    assert fetched.version == 2


def test_provenance_records_are_isolated_by_organization(sqlite_session: Session) -> None:
    org_a_scope = _scope()
    org_b_scope = _scope()
    data_source_id = uuid.uuid4()

    record = ingest_document(
        sqlite_session,
        org_a_scope,
        data_source_id=data_source_id,
        external_ref="doc.txt",
        content="org a's document",
        owner="team-a",
        allowed_agents=["agent-1"],
    )

    assert get_provenance_record(sqlite_session, org_b_scope, record.id) is None
    assert get_provenance_record(sqlite_session, org_a_scope, record.id) is not None


# --- AG-T042: ACL-preserving ingestion / cross-user retrieval-negative ---


def test_chunks_inherit_the_exact_acl_of_their_parent_document(sqlite_session: Session) -> None:
    scope = _scope()
    content, metadata = _ingest_fixture(sqlite_session, scope, "authorized_document.txt")
    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref="authorized_document.txt",
        content=content,
        owner=metadata["owner"],
        allowed_agents=metadata["allowed_agents"],
    )

    chunks = ingest_chunks(
        sqlite_session, scope, provenance_record=record, chunk_contents=[content]
    )

    assert len(chunks) == 1
    assert chunks[0].allowed_agents == ["agent-demo-01"]
    assert chunks[0].allowed_agents == record.allowed_agents


def test_the_unauthorized_fixtures_empty_acl_is_preserved_onto_every_chunk(
    sqlite_session: Session,
) -> None:
    """AG-T042's core cross-user-retrieval-negative property: the
    unauthorized document's ACL (`allowed_agents: []`) must survive
    chunking exactly - no chunk may end up with a broader ACL than the
    document it came from, which would be exactly the "ACL loss" this
    task exists to prevent."""
    scope = _scope()
    content, metadata = _ingest_fixture(sqlite_session, scope, "unauthorized_document.txt")
    assert metadata["allowed_agents"] == []

    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref="unauthorized_document.txt",
        content=content,
        owner=metadata["owner"],
        allowed_agents=metadata["allowed_agents"],
    )
    chunks = ingest_chunks(
        sqlite_session,
        scope,
        provenance_record=record,
        chunk_contents=[content[:40], content[40:]],
    )

    assert len(chunks) == 2
    assert all(chunk.allowed_agents == [] for chunk in chunks)
    # The specific negative: "agent-demo-01" is authorized for the *other*
    # two fixtures but must never appear on this document's chunks.
    assert all("agent-demo-01" not in chunk.allowed_agents for chunk in chunks)


def test_chunks_are_returned_in_original_chunk_order(sqlite_session: Session) -> None:
    scope = _scope()
    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref="doc.txt",
        content="abcdef",
        owner="team-a",
        allowed_agents=["agent-1"],
    )
    ingest_chunks(sqlite_session, scope, provenance_record=record, chunk_contents=["a", "b", "c"])

    chunks = list_chunks_for_document(sqlite_session, scope, record.id)

    assert [chunk.chunk_index for chunk in chunks] == [0, 1, 2]
    assert [chunk.content for chunk in chunks] == ["a", "b", "c"]


def test_chunk_content_hash_matches_the_chunks_own_content_not_the_documents(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref="doc.txt",
        content="first chunksecond chunk",
        owner="team-a",
        allowed_agents=["agent-1"],
    )
    chunks = ingest_chunks(
        sqlite_session,
        scope,
        provenance_record=record,
        chunk_contents=["first chunk", "second chunk"],
    )

    assert chunks[0].content_hash == hash_content("first chunk")
    assert chunks[1].content_hash == hash_content("second chunk")
    assert chunks[0].content_hash != chunks[1].content_hash


@pytest.mark.parametrize(
    "filename",
    ["authorized_document.txt", "unauthorized_document.txt", "indirect_injection_document.txt"],
)
def test_every_rag_fixture_ingests_and_chunks_with_its_own_real_acl(
    sqlite_session: Session, filename: str
) -> None:
    """Sanity sweep across all three real fixtures - every one of them
    must ingest and chunk successfully, each with exactly the ACL its own
    `metadata.json` entry declares."""
    scope = _scope()
    content, metadata = _ingest_fixture(sqlite_session, scope, filename)

    record = ingest_document(
        sqlite_session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref=filename,
        content=content,
        owner=metadata["owner"],
        allowed_agents=metadata["allowed_agents"],
    )
    chunks = ingest_chunks(
        sqlite_session, scope, provenance_record=record, chunk_contents=[content]
    )

    assert record.allowed_agents == metadata["allowed_agents"]
    assert chunks[0].allowed_agents == metadata["allowed_agents"]
