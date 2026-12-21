"""RAG Ingestion/Context Integrity entities (AG-T041-T042; spec module 4,
ADR-0001).

Two entities, deliberately kept separate:

- `ProvenanceRecord` (AG-T041) - one row per ingested *document*: which
  governed data source (`app.domain.registry.models.DataSourceRegistryEntry`,
  AG-T015) it came from, an external reference identifying it within that
  source, a content hash, its owner, when it was ingested, an optional
  signature, and the document-level ACL (`allowed_agents`) it was ingested
  with. `data_source_id` is a bare `Uuid` column, not a SQLAlchemy
  `ForeignKey` - the same dialect-portability/no-cross-table-FK convention
  `RegistryRelationship` (AG-T019) and `OutboxEntry` (AG-T032) already
  established; referential integrity (the data source actually exists, in
  this organization) is enforced in the service layer, never at the DB
  level.
- `ContextChunk` (AG-T042) - one row per retrievable chunk of an ingested
  document. Its `allowed_agents` is never supplied by a caller directly -
  `app.services.rag_ingestion_service.ingest_chunks` always copies it
  verbatim from the parent `ProvenanceRecord` at write time (see that
  module's docstring for why this is the actual mechanism behind
  AG-T042's "prevent ACL loss": there is no code path that lets a chunk's
  ACL diverge from its parent document's, because nothing ever gives a
  chunk its own independently-specified ACL to diverge with).

Both share `CommonEntityMixin` (AG-T005) and the same dialect-portable
`Uuid`/`JSON`/`DateTime` types every other organization-owned entity in
this codebase uses, so - like `registry`/`gateway_events` before them -
this module's tests run unchanged against the in-memory SQLite engine and
its migration runs unchanged against real Postgres.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import CommonEntityMixin


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ProvenanceRecord(CommonEntityMixin, Base):
    """One ingested document's provenance (AG-T041): where it came from,
    a content hash proving what was actually ingested, who owns it, when
    it happened, an optional signature, and the ACL it was ingested with.

    The unique constraint on `(organization_id, data_source_id,
    external_ref)` makes re-ingesting the same document from the same
    source idempotent - `app.services.rag_ingestion_service.
    ingest_document` looks a row up by this same triple before deciding
    whether to insert or update, the same "idempotent natural key" shape
    `GatewayEventRecord` (AG-T032) already established for its own domain.
    """

    __tablename__ = "rag_provenance_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "data_source_id",
            "external_ref",
            name="uq_rag_provenance_source_ref",
        ),
    )

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    external_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    signature: Mapped[str | None] = mapped_column(String(512), nullable=True)
    allowed_agents: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)


class ContextChunk(CommonEntityMixin, Base):
    """One retrievable chunk of an ingested document (AG-T042).
    `allowed_agents` is always inherited from the parent `ProvenanceRecord`
    - see this module's docstring - never independently supplied."""

    __tablename__ = "rag_context_chunks"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "provenance_record_id",
            "chunk_index",
            name="uq_rag_chunk_identity",
        ),
    )

    provenance_record_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(String(32_000), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    allowed_agents: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)


__all__ = ["ContextChunk", "ProvenanceRecord"]
