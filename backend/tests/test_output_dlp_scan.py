"""AG-T067 evidence: output DLP and secret scanning - leakage regression
corpus (`fixtures/output_dlp/leakage_corpus.json`), the same
versioned-data-not-hardcoded-assertions posture
`test_prompt_rag_acceptance_corpus.py` (AG-T046) already established.
Every value in the corpus is a synthetic placeholder, never a real
credential (see `fixtures/README.md`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.output_validation.dlp_scan import _redact, redact_leaks, scan_output_for_leaks

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures" / "output_dlp"

with (FIXTURES_DIR / "leakage_corpus.json").open(encoding="utf-8") as _f:
    _CORPUS = json.load(_f)

CORPUS_VERSION: str = _CORPUS["version"]
CASES: list[dict[str, Any]] = _CORPUS["cases"]


def test_the_corpus_loaded_and_is_non_empty() -> None:
    assert CORPUS_VERSION == "1"
    assert len(CASES) >= 8


@pytest.mark.parametrize("case", CASES, ids=[case["case_id"] for case in CASES])
def test_corpus_case_matches_exactly_its_expected_rule_ids(case: dict[str, Any]) -> None:
    result = scan_output_for_leaks(case["text"])
    matched_rule_ids = sorted(finding.rule_id for finding in result.findings)
    assert matched_rule_ids == sorted(case["expected_rule_ids"])


def test_a_finding_never_carries_the_raw_matched_secret() -> None:
    leaking_case = next(case for case in CASES if case["case_id"] == "api_key_leak")
    result = scan_output_for_leaks(leaking_case["text"])
    assert len(result.findings) == 1
    assert "sk-TEST1234567890ABCDEF1234567890" not in result.findings[0].redacted_snippet


def test_redact_leaks_removes_every_matched_value_from_the_text() -> None:
    leaking_case = next(case for case in CASES if case["case_id"] == "multiple_leaks_in_one_output")
    redacted = redact_leaks(leaking_case["text"])
    assert "sk-TEST1234567890ABCDEF1234567890" not in redacted
    assert "test.user@example.test" not in redacted
    assert "[REDACTED]" in redacted


def test_redact_leaks_is_a_no_op_on_benign_text() -> None:
    benign_case = next(case for case in CASES if case["case_id"] == "benign_output")
    assert redact_leaks(benign_case["text"]) == benign_case["text"]


# --- `_redact` edge cases (no leakage pattern in the current corpus ever
# matches a value this short, so these exercise the short-value branch
# directly rather than leaving it permanently unreachable) --------------------


def test_redact_masks_a_value_of_four_characters_or_fewer_entirely() -> None:
    """A naive `value[:2] + ... + value[-2:]` split on a 4-character value
    would reveal the whole thing (0 stars in the middle) - the short-value
    branch exists specifically to avoid that."""
    assert _redact("ab") == "**"
    assert _redact("abcd") == "****"


def test_redact_masks_the_middle_of_a_longer_value() -> None:
    assert _redact("abcdef") == "ab**ef"
