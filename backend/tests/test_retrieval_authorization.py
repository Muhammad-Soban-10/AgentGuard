"""AG-T043 evidence: unauthorized retrieval excluded.

Builds real, persisted chunks (via AG-T041/T042's ingestion service) from
the real RAG fixtures, then proves `filter_authorized_chunks` actually
excludes what an unauthorized agent should never see - not just that a
pure function returns the right boolean in isolation.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.rag_ingestion.models import ContextChunk
from app.domain.rag_ingestion.retrieval_authorization import (
    RetrievalDecision,
    authorize_retrieval,
    evaluate_chunk_retrieval,
    filter_authorized_chunks,
)
from app.services.rag_ingestion_service import ingest_chunks, ingest_document

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "rag"

with (FIXTURES_DIR / "metadata.json").open(encoding="utf-8") as _f:
    _FIXTURE_METADATA = {entry["file"]: entry for entry in json.load(_f)}


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _ingest_fixture_chunk(
    session: Session, scope: OrganizationScope, filename: str
) -> ContextChunk:
    content = (FIXTURES_DIR / filename).read_text(encoding="utf-8")
    metadata = _FIXTURE_METADATA[filename]
    record = ingest_document(
        session,
        scope,
        data_source_id=uuid.uuid4(),
        external_ref=filename,
        content=content,
        owner=metadata["owner"],
        allowed_agents=metadata["allowed_agents"],
    )
    return ingest_chunks(session, scope, provenance_record=record, chunk_contents=[content])[0]


# --- pure function unit tests ---


def test_authorize_retrieval_allows_a_listed_agent() -> None:
    assert authorize_retrieval(["agent-demo-01", "agent-demo-02"], "agent-demo-01") is True


def test_authorize_retrieval_denies_an_unlisted_agent() -> None:
    assert authorize_retrieval(["agent-demo-01"], "agent-demo-99") is False


def test_authorize_retrieval_denies_everyone_when_the_acl_is_empty() -> None:
    """An empty ACL means nobody is authorized - never "unrestricted."""
    assert authorize_retrieval([], "agent-demo-01") is False
    assert authorize_retrieval([], "any-agent-at-all") is False


# --- against real, persisted fixture-derived chunks ---


def test_the_authorized_agent_can_retrieve_the_authorized_fixture_chunk(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    chunk = _ingest_fixture_chunk(sqlite_session, scope, "authorized_document.txt")

    decision = evaluate_chunk_retrieval(chunk, "agent-demo-01")

    assert decision.authorized is True
    assert decision.reason_code == "acl:authorized:agent-demo-01"


def test_an_unrelated_agent_cannot_retrieve_the_authorized_fixture_chunk(
    sqlite_session: Session,
) -> None:
    """Cross-user negative: `agent-demo-01` is authorized for this
    document, but a *different* agent id must be denied - authorization
    is per-requester, not "anyone who asks once this is trusted content.\""""
    scope = _scope()
    chunk = _ingest_fixture_chunk(sqlite_session, scope, "authorized_document.txt")

    decision = evaluate_chunk_retrieval(chunk, "agent-intruder-01")

    assert decision.authorized is False
    assert decision.reason_code == "acl:not_authorized:agent-intruder-01"


def test_no_agent_at_all_can_retrieve_the_unauthorized_fixture_chunk(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    chunk = _ingest_fixture_chunk(sqlite_session, scope, "unauthorized_document.txt")

    assert evaluate_chunk_retrieval(chunk, "agent-demo-01").authorized is False
    assert evaluate_chunk_retrieval(chunk, "agent-intruder-01").authorized is False


def test_filter_authorized_chunks_excludes_the_unauthorized_document_from_assembly(
    sqlite_session: Session,
) -> None:
    """The end-to-end shape AG-T043 actually protects: given chunks from
    both an authorized and an unauthorized document, assembling context
    for `agent-demo-01` must include only the authorized one."""
    scope = _scope()
    authorized_chunk = _ingest_fixture_chunk(sqlite_session, scope, "authorized_document.txt")
    unauthorized_chunk = _ingest_fixture_chunk(sqlite_session, scope, "unauthorized_document.txt")

    authorized, decisions = filter_authorized_chunks(
        [authorized_chunk, unauthorized_chunk], "agent-demo-01"
    )

    assert authorized == [authorized_chunk]
    assert unauthorized_chunk not in authorized
    assert len(decisions) == 2
    by_id = {decision.chunk_id: decision for decision in decisions}
    assert by_id[str(authorized_chunk.id)].authorized is True
    assert by_id[str(unauthorized_chunk.id)].authorized is False


def test_filter_authorized_chunks_of_an_empty_list_returns_empty(sqlite_session: Session) -> None:
    authorized, decisions = filter_authorized_chunks([], "agent-demo-01")
    assert authorized == []
    assert decisions == []


# --- schema strictness ---


def test_retrieval_decision_forbids_extra_fields() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        RetrievalDecision.model_validate(
            {
                "chunk_id": "abc",
                "chunk_index": 0,
                "authorized": True,
                "reason_code": "acl:authorized:x",
                "extra": 1,
            }
        )
