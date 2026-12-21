"""RAG ingestion repositories (AG-T041-T042; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.domain.rag_ingestion.models import ContextChunk, ProvenanceRecord
from app.repositories.base import OrganizationScopedRepository


class ProvenanceRecordRepository(OrganizationScopedRepository[ProvenanceRecord]):
    model = ProvenanceRecord

    def get_by_source_ref(
        self, data_source_id: uuid.UUID, external_ref: str
    ) -> ProvenanceRecord | None:
        """Look up the (at most one, per the model's unique constraint) row
        for this document, the mechanism `ingest_document` uses to decide
        "update this existing provenance record" vs. "create a new one" -
        re-ingesting the same document is idempotent rather than
        duplicating, the same idempotent-natural-key shape
        `OrganizationScopedRepository.get_by_source_record_id` already
        established for generic imports (AG-T020)."""
        query = self.scope.query(self.model).where(
            cast(Any, self.model).data_source_id == data_source_id,
            cast(Any, self.model).external_ref == external_ref,
        )
        return self.session.execute(query).scalars().first()


class ContextChunkRepository(OrganizationScopedRepository[ContextChunk]):
    model = ContextChunk

    def list_for_provenance_record(self, provenance_record_id: uuid.UUID) -> list[ContextChunk]:
        """All chunks belonging to one ingested document, ordered by
        `chunk_index` - retrieval/authorization/scoring always needs a
        document's chunks in their original order, never an arbitrary
        one."""
        chunks = [
            chunk for chunk in self.list_all() if chunk.provenance_record_id == provenance_record_id
        ]
        return sorted(chunks, key=lambda chunk: chunk.chunk_index)


__all__ = ["ContextChunkRepository", "ProvenanceRecordRepository"]
