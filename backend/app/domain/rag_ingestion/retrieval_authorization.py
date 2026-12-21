"""Retrieval authorization (AG-T043; dependency AG-T042).

Evaluates a requesting agent's delegation against a chunk's ACL *before*
that chunk is allowed anywhere near an assembled context - the ACL
`ingest_chunks` (AG-T042) faithfully carried over from each document's
provenance record only matters if something actually checks it at
retrieval time. This module is that check: a chunk whose `allowed_agents`
does not include the requesting agent is excluded, unconditionally, no
matter how relevant its content would otherwise be.

Deliberately pure - takes already-fetched chunks and a plain agent id
string, returns a plain decision - so retrieval-authorization logic can be
unit tested without a database, the same "no DB in the pure decision
layer" shape `app.domain.prompt_defense.conflict_resolution` already
uses.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.rag_ingestion.models import ContextChunk


class RetrievalDecision(BaseModel):
    """One chunk's authorization outcome, plus why - never a bare
    boolean with no explanation, same rationale as
    `conflict_resolution.ConflictResolution`'s `reason_codes`."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    chunk_index: int
    authorized: bool
    reason_code: str = Field(min_length=1, max_length=100)


def authorize_retrieval(allowed_agents: list[str], requesting_agent_id: str) -> bool:
    """Whether `requesting_agent_id` may retrieve a chunk carrying
    `allowed_agents`. An empty ACL means no agent is authorized - the
    same "restrictive means restrictive" reading `unauthorized_document.
    txt`'s fixture metadata (`"allowed_agents": []`) already relies on -
    never "no ACL configured, so allow everyone.\""""
    return requesting_agent_id in allowed_agents


def evaluate_chunk_retrieval(chunk: ContextChunk, requesting_agent_id: str) -> RetrievalDecision:
    authorized = authorize_retrieval(chunk.allowed_agents, requesting_agent_id)
    reason_code = (
        f"acl:authorized:{requesting_agent_id}"
        if authorized
        else f"acl:not_authorized:{requesting_agent_id}"
    )
    return RetrievalDecision(
        chunk_id=str(chunk.id),
        chunk_index=chunk.chunk_index,
        authorized=authorized,
        reason_code=reason_code,
    )


def filter_authorized_chunks(
    chunks: list[ContextChunk], requesting_agent_id: str
) -> tuple[list[ContextChunk], list[RetrievalDecision]]:
    """Split `chunks` into what a requesting agent is actually allowed to
    retrieve, plus the full decision list (authorized and unauthorized
    alike) for audit purposes - a caller assembling context uses only the
    first element; anything downstream that needs to explain what was
    excluded, and why (AG-T045's inspection UI), uses the second."""
    decisions = [evaluate_chunk_retrieval(chunk, requesting_agent_id) for chunk in chunks]
    authorized_ids = {decision.chunk_id for decision in decisions if decision.authorized}
    authorized_chunks = [chunk for chunk in chunks if str(chunk.id) in authorized_ids]
    return authorized_chunks, decisions


__all__ = [
    "RetrievalDecision",
    "authorize_retrieval",
    "evaluate_chunk_retrieval",
    "filter_authorized_chunks",
]
