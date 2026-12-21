"""AG-T081 evidence (domain layer): the pure policy DSL - parsing/
validation, evaluation, change-preview diffing, and dry-run test
summarization - independent of the database or API layer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.identifiers import IdentifierError
from app.domain.policy_admin.enums import PolicyRuleDecision
from app.domain.policy_admin.models import PolicyVersion
from app.domain.policy_admin.rule_dsl import (
    PolicyContentError,
    PolicyTestCase,
    diff_policy_contents,
    evaluate_policy,
    parse_policy_content,
    run_policy_tests,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_POLICY_PATH = REPO_ROOT / "fixtures" / "policies" / "policy_v1.json"


def _demo_policy_raw() -> dict[str, object]:
    raw: dict[str, object] = json.loads(DEMO_POLICY_PATH.read_text(encoding="utf-8"))
    return raw


def test_the_seeded_demo_policy_fixture_parses_successfully() -> None:
    content = parse_policy_content(_demo_policy_raw())

    assert content.policy_id == "demo-policy"
    assert content.content_version == 1
    assert content.default_decision == PolicyRuleDecision.ALLOW
    assert len(content.rules) == 3
    assert {rule.name for rule in content.rules} == {
        "read-only-tools",
        "high-risk-tools",
        "seeded-secret-output",
    }


def test_decision_values_are_accepted_case_insensitively() -> None:
    raw = {
        "policy_id": "p",
        "version": 1,
        "rules": [{"name": "r1", "when": {"k": "v"}, "decision": "Require_Approval"}],
    }

    content = parse_policy_content(raw)

    assert content.rules[0].decision == PolicyRuleDecision.REQUIRE_APPROVAL


@pytest.mark.parametrize(
    "raw",
    [
        "not a dict",
        {"version": 1, "rules": []},
        {"policy_id": "p", "rules": []},
        {"policy_id": "p", "version": "1", "rules": []},
        {"policy_id": "p", "version": 1, "rules": []},
        {"policy_id": "p", "version": 1, "rules": "not a list"},
        {"policy_id": "p", "version": 1, "rules": [{"when": {"k": "v"}, "decision": "allow"}]},
        {"policy_id": "p", "version": 1, "rules": [{"name": "r", "decision": "allow"}]},
        {"policy_id": "p", "version": 1, "rules": [{"name": "r", "when": {}, "decision": "allow"}]},
        {
            "policy_id": "p",
            "version": 1,
            "rules": [{"name": "r", "when": {"k": "v"}, "decision": "not-a-decision"}],
        },
        {
            "policy_id": "p",
            "version": 1,
            "rules": [{"name": "r", "when": {"k": "v"}, "decision": ""}],
        },
        {"policy_id": "p", "version": 1, "rules": ["not-an-object"]},
        {
            "policy_id": "p",
            "version": 1,
            "rules": [{"name": "r", "when": {"k": 1}, "decision": "allow"}],
        },
        {
            "policy_id": "p",
            "version": 1,
            "rules": [
                {"name": "dup", "when": {"k": "v"}, "decision": "allow"},
                {"name": "dup", "when": {"k": "w"}, "decision": "block"},
            ],
        },
    ],
)
def test_malformed_policy_content_is_rejected(raw: object) -> None:
    with pytest.raises(PolicyContentError):
        parse_policy_content(raw)


def test_evaluate_policy_matches_the_first_rule_whose_when_is_satisfied() -> None:
    content = parse_policy_content(_demo_policy_raw())

    result = evaluate_policy(content, {"side_effect_class": "read_only"})

    assert result.decision == PolicyRuleDecision.ALLOW
    assert result.matched_rule == "read-only-tools"


def test_evaluate_policy_falls_back_to_the_default_decision_when_nothing_matches() -> None:
    content = parse_policy_content(_demo_policy_raw())

    result = evaluate_policy(content, {"side_effect_class": "write"})

    assert result.decision == PolicyRuleDecision.ALLOW
    assert result.matched_rule is None


def test_evaluate_policy_requires_every_when_key_to_match_not_just_one() -> None:
    raw = {
        "policy_id": "p",
        "version": 1,
        "rules": [
            {
                "name": "multi-key",
                "when": {"a": "1", "b": "2"},
                "decision": "block",
            }
        ],
    }
    content = parse_policy_content(raw)

    partial = evaluate_policy(content, {"a": "1"})
    full = evaluate_policy(content, {"a": "1", "b": "2"})

    assert partial.matched_rule is None
    assert full.matched_rule == "multi-key"


def test_diff_with_no_prior_version_reports_every_rule_as_added() -> None:
    new_content = parse_policy_content(_demo_policy_raw())

    preview = diff_policy_contents(None, new_content)

    assert set(preview.added_rules) == {
        "read-only-tools",
        "high-risk-tools",
        "seeded-secret-output",
    }
    assert preview.removed_rules == ()
    assert preview.changed_rules == ()
    assert preview.default_decision_changed is False


def test_diff_reports_added_removed_and_changed_rules() -> None:
    old = parse_policy_content(
        {
            "policy_id": "p",
            "version": 1,
            "rules": [
                {"name": "kept-same", "when": {"a": "1"}, "decision": "allow"},
                {"name": "changed", "when": {"a": "1"}, "decision": "allow"},
                {"name": "removed", "when": {"a": "1"}, "decision": "allow"},
            ],
        }
    )
    new = parse_policy_content(
        {
            "policy_id": "p",
            "version": 2,
            "default_decision": "block",
            "rules": [
                {"name": "kept-same", "when": {"a": "1"}, "decision": "allow"},
                {"name": "changed", "when": {"a": "1"}, "decision": "block"},
                {"name": "added", "when": {"a": "1"}, "decision": "allow"},
            ],
        }
    )

    preview = diff_policy_contents(old, new)

    assert preview.added_rules == ("added",)
    assert preview.removed_rules == ("removed",)
    assert preview.changed_rules == ("changed",)
    assert preview.default_decision_changed is True


def test_run_policy_tests_reports_pass_and_fail_cases() -> None:
    content = parse_policy_content(_demo_policy_raw())
    cases = [
        PolicyTestCase(
            name="read_only_allowed",
            facts={"side_effect_class": "read_only"},
            expected_decision=PolicyRuleDecision.ALLOW,
        ),
        PolicyTestCase(
            name="deliberately_wrong_expectation",
            facts={"side_effect_class": "read_only"},
            expected_decision=PolicyRuleDecision.BLOCK,
        ),
    ]

    summary = run_policy_tests(content, cases)

    assert summary.total_cases == 2
    assert summary.passed_cases == 1
    assert summary.failed_cases == 1
    passed_result = next(r for r in summary.results if r.name == "read_only_allowed")
    failed_result = next(r for r in summary.results if r.name == "deliberately_wrong_expectation")
    assert passed_result.passed is True
    assert failed_result.passed is False
    assert failed_result.actual_decision == PolicyRuleDecision.ALLOW


def test_run_policy_tests_with_no_cases_is_a_valid_empty_summary() -> None:
    content = parse_policy_content(_demo_policy_raw())

    summary = run_policy_tests(content, [])

    assert summary == run_policy_tests(content, [])
    assert summary.total_cases == 0
    assert summary.passed_cases == 0
    assert summary.failed_cases == 0


def test_a_policy_version_with_an_unknown_status_raises_on_construction() -> None:
    """`PolicyVersion.status` is validated at the model layer (not just by
    `activate_policy_version`'s own callers), the same defense-in-depth
    posture `MemoryCompartment.tier`/`MemoryProvenanceRecord.operation`
    already apply to their own enum-backed columns."""
    with pytest.raises(IdentifierError, match="status"):
        PolicyVersion(
            policy_id="demo-policy",
            version=1,
            content={},
            status="not-a-real-status",
            source="unit-test",
            created_by="tester",
        )
