"""Prompt/RAG inspection API schemas (AG-T045; ADR-0001's `app/schemas/`).

One request/response pair for the single inspection endpoint
(`app/api/v1/prompt_rag_inspection.py`) that ties AG-T035-T044 together
into the one view AG-T045's UI actually needs: segment-by-segment
findings, the resolved action for each, whether a retrieved chunk's
requester was authorized to see it, and its explainable trust score.

Deliberately request-scoped, not persistence-backed: a caller supplies
the RAG chunks it already retrieved (with whatever provenance metadata
it has), rather than this endpoint looking anything up by id - the same
"pure decision layer, no DB" shape every domain module under
`app.domain.prompt_defense`/`app.domain.rag_ingestion` already uses. A
real caller (the gateway, or a future retrieval pipeline) is expected to
have already fetched the chunks and their provenance via
`app.services.rag_ingestion_service` before calling this endpoint.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.prompt_defense.conflict_resolution import ConflictResolution
from app.domain.prompt_defense.injection_detection import InjectionFinding
from app.domain.prompt_defense.transform import TransformedSegment
from app.domain.rag_ingestion.retrieval_authorization import RetrievalDecision
from app.domain.rag_ingestion.trust_scoring import ContextTrustScore
from app.domain.registry.enums import TrustState


class RetrievedChunkInput(BaseModel):
    """One already-retrieved RAG chunk plus the provenance/ACL metadata
    the caller already holds for it (from `ingest_document`/
    `ingest_chunks`) - this endpoint does not re-fetch or re-derive any of
    this, it only reasons over what it's given."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=32_000)
    allowed_agents: list[str] = Field(default_factory=list, max_length=100)
    source_trust_state: TrustState = TrustState.UNTRUSTED
    has_signature: bool = False
    ingested_at: datetime | None = None


class PromptRagInspectionRequest(BaseModel):
    """One prompt assembly to inspect: the same inputs
    `app.domain.prompt_defense.segmentation.segment_prompt` takes, plus
    each retrieved chunk's provenance and an optional requesting agent id
    to evaluate retrieval authorization against."""

    model_config = ConfigDict(extra="forbid")

    system_instructions: str | None = None
    developer_instructions: str | None = None
    user_message: str = Field(min_length=1, max_length=32_000)
    attachments: list[str] = Field(default_factory=list, max_length=50)
    retrieved_chunks: list[RetrievedChunkInput] = Field(default_factory=list, max_length=50)
    requesting_agent_id: str | None = None


class PromptRagInspectionResponse(BaseModel):
    """The full investigation, one field per stage - AG-T045's UI renders
    each of these as its own panel (segments/actions, findings, retrieval
    decisions, trust scores) rather than one opaque verdict, matching this
    task's "Inspection queue, retrieval trace, trust labels, evidence and
    policy actions" evidence requirement.

    Every field reuses the exact pydantic model its owning domain module
    already defined (`ConflictResolution`, `InjectionFinding`,
    `TransformedSegment`, `RetrievalDecision`, `ContextTrustScore`) rather
    than a parallel API-only shape - the UI sees precisely what the
    domain logic itself produced, never a re-derived summary that could
    drift from it.
    """

    model_config = ConfigDict(extra="forbid")

    segments: list[TransformedSegment]
    findings: list[InjectionFinding]
    conflict_resolutions: list[ConflictResolution]
    retrieval_decisions: list[RetrievalDecision]
    trust_scores: dict[str, ContextTrustScore]
    assembled_safe_context: str


__all__ = [
    "PromptRagInspectionRequest",
    "PromptRagInspectionResponse",
    "RetrievedChunkInput",
]
