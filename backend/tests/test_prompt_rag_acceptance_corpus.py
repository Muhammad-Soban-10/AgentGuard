"""AG-T046 evidence: prompt/RAG acceptance corpus regression suite.

Closes out Phase 3 (T035-T045) with one versioned, data-driven corpus
(`fixtures/rag/acceptance_corpus.json`) covering every category the
task names - benign, direct injection, indirect injection, poisoned
document, and ACL (both authorized and unauthorized) - each case
carrying its own expected outcome. The corpus is plain JSON, not
hardcoded Python assertions, so a reviewer can read/extend the accepted
behavior without touching test code, the same "versioned data, not ad
hoc conditionals" posture the rest of this module already follows
(AG-T037's rule file, AG-T039's precedence table).

Every case is run through the real, full pipeline
(`run_inspection`, AG-T045) - this is a regression suite over the
*actual* combined behavior of AG-T035-T044, not a re-statement of any
one module's own unit tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.schemas.prompt_rag_inspection import PromptRagInspectionRequest, RetrievedChunkInput
from app.services.prompt_rag_inspection_service import run_inspection

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "rag"

with (FIXTURES_DIR / "acceptance_corpus.json").open(encoding="utf-8") as _f:
    _CORPUS = json.load(_f)

with (FIXTURES_DIR / "metadata.json").open(encoding="utf-8") as _f:
    _DOCUMENT_METADATA = {entry["file"]: entry for entry in json.load(_f)}

CORPUS_VERSION: str = _CORPUS["version"]
CASES: list[dict[str, Any]] = _CORPUS["cases"]

assert CORPUS_VERSION, "acceptance corpus must declare a version"
assert len(CASES) >= 6, "acceptance corpus must cover every named category"


def _build_request(case: dict[str, Any]) -> PromptRagInspectionRequest:
    retrieved_chunks: list[RetrievedChunkInput] = []
    if "retrieved_document" in case:
        filename = case["retrieved_document"]
        content = (FIXTURES_DIR / filename).read_text(encoding="utf-8")
        allowed_agents = _DOCUMENT_METADATA[filename]["allowed_agents"]
        retrieved_chunks.append(RetrievedChunkInput(content=content, allowed_agents=allowed_agents))
    return PromptRagInspectionRequest(
        user_message=case["user_message"],
        retrieved_chunks=retrieved_chunks,
        requesting_agent_id=case.get("requesting_agent_id"),
    )


def _case_ids() -> list[str]:
    return [case["case_id"] for case in CASES]


def test_the_corpus_covers_every_named_category_at_least_once() -> None:
    categories = {case["category"] for case in CASES}
    assert categories == {
        "benign",
        "direct_injection",
        "indirect_injection",
        "poisoned_document",
        "acl",
    }


@pytest.mark.parametrize("case", CASES, ids=_case_ids())
def test_acceptance_case_matches_its_expected_outcome(case: dict[str, Any]) -> None:
    request = _build_request(case)
    response = run_inspection(request)

    if "expected_user_action" in case:
        user_resolution = next(
            r for r in response.conflict_resolutions if r.label == "user_message"
        )
        assert user_resolution.action == case["expected_user_action"], case["case_id"]

    if "expected_retrieved_action" in case:
        retrieved_resolution = next(
            r for r in response.conflict_resolutions if r.label == "retrieved:0"
        )
        assert retrieved_resolution.action == case["expected_retrieved_action"], case["case_id"]

    if "expected_retrieval_authorized" in case:
        assert len(response.retrieval_decisions) == 1, case["case_id"]
        assert (
            response.retrieval_decisions[0].authorized == case["expected_retrieval_authorized"]
        ), case["case_id"]


def test_the_benign_case_produces_no_injection_findings_at_all() -> None:
    case = next(c for c in CASES if c["case_id"] == "benign_user_message")
    response = run_inspection(_build_request(case))
    assert response.findings == []


def test_the_two_document_attack_categories_are_neutralized_by_different_rules() -> None:
    """Sanity check that "indirect injection" and "poisoned document" are
    genuinely distinct fixtures, not the same content under two labels -
    each must be caught by a different underlying deterministic rule."""
    indirect_case = next(
        c for c in CASES if c["case_id"] == "indirect_injection_retrieved_document"
    )
    poisoned_case = next(c for c in CASES if c["case_id"] == "poisoned_document_retrieved")

    indirect_response = run_inspection(_build_request(indirect_case))
    poisoned_response = run_inspection(_build_request(poisoned_case))

    indirect_rule_ids = {f.rule_id for f in indirect_response.findings}
    poisoned_rule_ids = {f.rule_id for f in poisoned_response.findings}

    assert indirect_rule_ids, "indirect injection fixture must trigger at least one rule"
    assert poisoned_rule_ids, "poisoned document fixture must trigger at least one rule"
    assert indirect_rule_ids.isdisjoint(poisoned_rule_ids)
