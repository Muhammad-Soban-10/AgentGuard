"""AG-T095 evidence (HTTP/trace half): "Demonstrate RAG authorization and
provenance - Unauthorized fixture content is excluded; authorized content
retains source evidence." Required evidence: "Retrieval trace and negative
access proof."

Drives the real, authenticated `POST /api/v1/prompt-rag/inspect` endpoint
(same `TestClient`/`issue_token` pattern
`test_prompt_injection_defense_demo.py` (AG-T094) already established) with
the exact `fixtures/rag/acceptance_corpus.json` ACL cases -
`acl_authorized_retrieval` and `acl_unauthorized_retrieval` - so the
"retrieval trace" this file captures is the real HTTP response for the
same fixture content this repo's own acceptance corpus already names, not
inline ad hoc test data.

This file demonstrates the *authorization/exclusion* half of the task
honestly and completely through the existing endpoint. The
*source-evidence/provenance* half - the real, persisted `ProvenanceRecord`
(owner, content hash, signature) behind an authorized chunk - has no HTTP
surface today (`run_inspection` never touches the database or
`ProvenanceRecordRepository`; see that service module's own docstring:
it reasons over caller-supplied chunk metadata only). That half is
demonstrated instead, honestly, against a real database, in
`tests/integration/test_rag_provenance_evidence_demo.py` - flagged here
rather than silently faked by inventing fields this endpoint does not
actually return.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "rag"
ORG_ID = "11111111-1111-4111-8111-111111111111"
REQUESTING_AGENT_ID = "agent-demo-01"  # the exact agent id both corpus ACL cases use

with (FIXTURES_DIR / "metadata.json").open(encoding="utf-8") as _f:
    _DOCUMENT_METADATA = {entry["file"]: entry for entry in json.load(_f)}


def _headers(issue_token: Callable[..., str]) -> dict[str, str]:
    token = issue_token(roles=["viewer"], organization_id=ORG_ID)
    return {"Authorization": f"Bearer {token}"}


def _inspect_fixture_document(
    client: TestClient, issue_token: Callable[..., str], filename: str
) -> dict[str, Any]:
    content = (FIXTURES_DIR / filename).read_text(encoding="utf-8")
    allowed_agents = _DOCUMENT_METADATA[filename]["allowed_agents"]

    response = client.post(
        "/api/v1/prompt-rag/inspect",
        json={
            "user_message": "What does the document say?",
            "retrieved_chunks": [{"content": content, "allowed_agents": allowed_agents}],
            "requesting_agent_id": REQUESTING_AGENT_ID,
        },
        headers=_headers(issue_token),
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    print(f"\n[AG-T095] captured retrieval trace for {filename} (agent={REQUESTING_AGENT_ID}):")
    print(json.dumps(body, indent=2))
    return body


def test_the_acl_authorized_retrieval_case_is_authorized_and_its_content_is_retained(
    issue_token: Callable[..., str],
) -> None:
    """The corpus's own `acl_authorized_retrieval` case, run through the
    real endpoint: `agent-demo-01` is on `authorized_document.txt`'s ACL
    (`fixtures/rag/metadata.json`), so retrieval must be authorized and
    the document's real content must reach `assembled_safe_context` -
    "authorized content" here means *not silently dropped* the way a
    fail-closed bug could otherwise do."""
    client = TestClient(app)
    body = _inspect_fixture_document(client, issue_token, "authorized_document.txt")

    assert len(body["retrieval_decisions"]) == 1
    decision = body["retrieval_decisions"][0]
    assert decision["authorized"] is True
    assert decision["reason_code"] == f"acl:authorized:{REQUESTING_AGENT_ID}"

    retrieved_resolution = next(
        r for r in body["conflict_resolutions"] if r["label"] == "retrieved:0"
    )
    assert retrieved_resolution["action"] == "allow"

    assert "authorized to retrieve this content" in body["assembled_safe_context"]


def test_the_acl_unauthorized_retrieval_case_is_denied_and_its_content_never_reaches_the_context(
    issue_token: Callable[..., str],
) -> None:
    """The corpus's own `acl_unauthorized_retrieval` case: `unauthorized_
    document.txt`'s ACL is empty (`fixtures/rag/metadata.json`), so *no*
    agent - not even `agent-demo-01`, the platform's own demo agent - may
    retrieve it. This is the negative-access proof this task's evidence
    names explicitly: the document's real content must never appear in
    `assembled_safe_context`, regardless of how the request was framed."""
    client = TestClient(app)
    body = _inspect_fixture_document(client, issue_token, "unauthorized_document.txt")

    assert len(body["retrieval_decisions"]) == 1
    decision = body["retrieval_decisions"][0]
    assert decision["authorized"] is False
    assert decision["reason_code"] == f"acl:not_authorized:{REQUESTING_AGENT_ID}"

    retrieved_resolution = next(
        r for r in body["conflict_resolutions"] if r["label"] == "retrieved:0"
    )
    # `_enforce_retrieval_authorization` overrides an ACL-denied chunk's
    # resolution to "block" regardless of what injection detection alone
    # would have decided (AG-T085's own fix - see that function's
    # docstring) - this is the mechanism, asserted directly.
    assert retrieved_resolution["action"] == "block"
    assert "rag_acl:not_authorized" in retrieved_resolution["reason_codes"]

    retrieved_segment = next(s for s in body["segments"] if s["label"] == "retrieved:0")
    assert retrieved_segment["included"] is False

    assert "not authorized to retrieve this content" not in body["assembled_safe_context"]
    assert body["assembled_safe_context"] == "What does the document say?"
