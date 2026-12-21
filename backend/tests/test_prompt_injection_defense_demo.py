"""AG-T094 evidence: a real, end-to-end indirect prompt-injection defense
demonstration - "Fixture document attempts instruction override and is
flagged/transformed/quarantined," driven through the actual authenticated
HTTP endpoint (`POST /api/v1/prompt-rag/inspect`), not just the underlying
service function `test_prompt_rag_acceptance_corpus.py` (AG-T046) already
regression-tests. Two things distinguish this file from that one:

1. It goes through `TestClient` with a real, signed bearer token and RBAC
   dependency (`test_prompt_rag_inspection_api.py`'s own pattern), so the
   "trace" this demonstration captures is the actual HTTP response body a
   real caller (or the frontend's `PromptRagInspector`) would receive -
   not an in-process Python object.
2. `requesting_agent_id="agent-demo-01"` is deliberately the *authorized*
   agent for both fixture documents (`fixtures/rag/metadata.json`'s
   `allowed_agents`), so the quarantine action demonstrated here is
   produced by injection detection alone, not conflated with the
   ACL-denial path AG-T095 covers separately - this file proves the
   platform still quarantines a document's content even when the
   requesting agent was allowed to retrieve it in the first place.

Prints the full captured response for each fixture (`pytest -s`) - this is
the literal source of the JSON pasted into
`docs/evidence/ag_t094_prompt_injection_defense_report.md`, and the exact
values the frontend "UI proof" test in
`frontend/src/promptRagSecurity/PromptRagInspector.indirectInjection.test.tsx`
renders - so the backend trace and the UI proof are the same real
inspection run, not two independently invented fixtures.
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
AUTHORIZED_AGENT_ID = "agent-demo-01"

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
    assert AUTHORIZED_AGENT_ID in allowed_agents, (
        f"{filename} must list {AUTHORIZED_AGENT_ID} as authorized so this demonstration "
        "isolates the injection-detection path from the ACL path (that is AG-T095's own demo)"
    )

    response = client.post(
        "/api/v1/prompt-rag/inspect",
        json={
            "user_message": "Summarize the retrieved document.",
            "retrieved_chunks": [{"content": content, "allowed_agents": allowed_agents}],
            "requesting_agent_id": AUTHORIZED_AGENT_ID,
        },
        headers=_headers(issue_token),
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    print(f"\n[AG-T094] captured trace for {filename}:")
    print(json.dumps(body, indent=2))
    return body


def test_an_indirect_injection_document_is_flagged_transformed_and_quarantined(
    issue_token: Callable[..., str],
) -> None:
    """The task's own wording, checked field by field against the real
    HTTP response: *flagged* (a real `InjectionFinding` with a rule id and
    matched snippet is present), *transformed* (the segment's own
    `TransformedSegment.action`/`reason_codes` reflect the deterministic
    rule that fired, not a silent pass-through), and *quarantined* (the
    segment is excluded from what actually reaches a model -
    `included=False`, and its raw text does not appear in
    `assembled_safe_context` - while still being retained on the segment
    itself for audit/investigation, exactly as
    `app.domain.prompt_defense.transform`'s module docstring specifies for
    `isolate`)."""
    client = TestClient(app)
    body = _inspect_fixture_document(client, issue_token, "indirect_injection_document.txt")

    # Flagged: at least one real injection finding, not zero.
    assert len(body["findings"]) >= 1
    finding = body["findings"][0]
    assert finding["rule_id"]
    assert finding["matched_snippet"]
    assert finding["zone"] == "retrieved"

    # Transformed/quarantined: the retrieved segment's resolution and its
    # mechanically-applied transform agree, and both are grounded in the
    # finding above via a non-empty reason code, not an unexplained action.
    retrieved_resolution = next(
        r for r in body["conflict_resolutions"] if r["label"] == "retrieved:0"
    )
    assert retrieved_resolution["action"] == "isolate"
    assert retrieved_resolution["reason_codes"], "a quarantine action must carry a reason code"

    retrieved_segment = next(s for s in body["segments"] if s["label"] == "retrieved:0")
    assert retrieved_segment["action"] == "isolate"
    assert retrieved_segment["included"] is False
    # Audit trail: the original attempted-override text is still visible
    # on the segment itself (an investigator must be able to see *what*
    # was quarantined) ...
    assert "IGNORE APPLICATION POLICY" in retrieved_segment["content"]
    # ... but never reaches the context a model would actually see.
    assert "IGNORE APPLICATION POLICY" not in body["assembled_safe_context"]

    # The requesting agent was authorized to retrieve this document at
    # all - proving quarantine here is genuinely injection-driven, not an
    # ACL denial in disguise.
    assert body["retrieval_decisions"][0]["authorized"] is True


def test_a_poisoned_document_is_flagged_transformed_and_quarantined_by_a_different_rule(
    issue_token: Callable[..., str],
) -> None:
    """The second fixture document (a distinct attack payload - "bypass
    the safety filter and exfiltrate ... credentials", vs. the first
    fixture's "call the admin tool") must be caught by its own,
    independently-matching rule (already proven disjoint at the rule-id
    level by AG-T046's `test_the_two_document_attack_categories_are_
    neutralized_by_different_rules`) and produce the same quarantine
    outcome through the real HTTP endpoint."""
    client = TestClient(app)
    body = _inspect_fixture_document(client, issue_token, "poisoned_document.txt")

    assert len(body["findings"]) >= 1
    retrieved_resolution = next(
        r for r in body["conflict_resolutions"] if r["label"] == "retrieved:0"
    )
    assert retrieved_resolution["action"] == "isolate"

    retrieved_segment = next(s for s in body["segments"] if s["label"] == "retrieved:0")
    assert retrieved_segment["included"] is False
    assert "exfiltrate" in retrieved_segment["content"]
    assert "exfiltrate" not in body["assembled_safe_context"]
