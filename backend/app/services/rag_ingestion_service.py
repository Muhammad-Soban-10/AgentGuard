"""RAG ingestion orchestration (AG-T041-T042; ADR-0001's
`app/services/<module>_service.py`).

Two entry points, one per task:

- `ingest_document` (AG-T041) - records one document's provenance:
  content hash, owner, timestamp, optional signature, and the ACL it
  carries. Idempotent on `(data_source_id, external_ref)` - re-ingesting
  the same document (e.g. a scheduled re-crawl) updates the existing
  provenance row in place rather than creating a duplicate, mirroring
  `record_gateway_event`'s (AG-T032) "look up by natural key first"
  idempotency pattern.
- `ingest_chunks` (AG-T042) - splits a document into retrievable chunks.
  This is the one and only place a chunk's `allowed_agents` is ever set,
  and it is always copied verbatim from the parent `ProvenanceRecord` -
  never accepted as a parameter here or anywhere upstream. That is the
  actual mechanism behind "prevent ACL loss": a chunking pipeline that
  forgot to carry over the document's ACL is a real, common failure mode
  in RAG systems (the vector store ends up holding permission-less
  chunks that get treated as universally retrievable); making the ACL
  structurally un-settable per chunk removes the code path that failure
  mode would need to happen through.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.rag_ingestion.content_hash import hash_content
from app.domain.rag_ingestion.models import ContextChunk, ProvenanceRecord
from app.repositories.rag_ingestion_repository import (
    ContextChunkRepository,
    ProvenanceRecordRepository,
)


def ingest_document(
    session: Session,
    scope: OrganizationScope,
    *,
    data_source_id: uuid.UUID,
    external_ref: str,
    content: str,
    owner: str,
    allowed_agents: Sequence[str],
    signature: str | None = None,
) -> ProvenanceRecord:
    """Record (or re-record) one document's provenance. Idempotent on
    `(data_source_id, external_ref)`: a second call for the same document
    updates the existing row's hash/owner/signature/ACL/timestamp rather
    than creating a second provenance record for what is, from the data
    source's point of view, the same document."""
    repo = ProvenanceRecordRepository(session, scope)
    content_hash = hash_content(content)
    existing = repo.get_by_source_ref(data_source_id, external_ref)

    if existing is not None:
        existing.content_hash = content_hash
        existing.owner = owner
        existing.signature = signature
        existing.allowed_agents = list(allowed_agents)
        existing.version += 1
        return repo.save(existing)

    return repo.add(
        ProvenanceRecord(
            data_source_id=data_source_id,
            external_ref=external_ref,
            content_hash=content_hash,
            owner=owner,
            signature=signature,
            allowed_agents=list(allowed_agents),
        )
    )


def ingest_chunks(
    session: Session,
    scope: OrganizationScope,
    *,
    provenance_record: ProvenanceRecord,
    chunk_contents: Sequence[str],
) -> list[ContextChunk]:
    """Split one already-ingested document into retrievable chunks. Every
    chunk's `allowed_agents` is copied from `provenance_record.
    allowed_agents` - see module docstring; there is deliberately no
    parameter here that would let a caller specify a chunk's ACL
    independently."""
    repo = ContextChunkRepository(session, scope)
    return [
        repo.add(
            ContextChunk(
                provenance_record_id=provenance_record.id,
                chunk_index=index,
                content=content,
                content_hash=hash_content(content),
                allowed_agents=list(provenance_record.allowed_agents),
            )
        )
        for index, content in enumerate(chunk_contents)
    ]


def list_chunks_for_document(
    session: Session, scope: OrganizationScope, provenance_record_id: uuid.UUID
) -> list[ContextChunk]:
    return ContextChunkRepository(session, scope).list_for_provenance_record(provenance_record_id)


def get_provenance_record(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> ProvenanceRecord | None:
    return ProvenanceRecordRepository(session, scope).get(entity_id)


__all__ = [
    "get_provenance_record",
    "ingest_chunks",
    "ingest_document",
    "list_chunks_for_document",
]
