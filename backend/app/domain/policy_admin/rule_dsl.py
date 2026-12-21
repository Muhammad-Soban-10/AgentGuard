"""Generic versioned policy document DSL (AG-T081).

`fixtures/policies/policy_v1.json` is this module's own seed/demo content -
a small, generic rule language (`when` a fact-set matches, `decision`) that
is deliberately its own standalone administrable layer, distinct from (and
not wired into) the three existing specialized, code-owned rule engines
this repo already ships: `app.policies.prompt_defense.injection_rules`,
`app.policies.mcp_trust.downgrade_rules`, and
`app.domain.tool_authorization.policy_engine`. Those three remain the live
enforcement path for their own domains; this module is the administrable
policy-document layer the task asks for (import/edit, change preview,
dry-run tests, publish/rollback), evaluated by its own small, pure
`evaluate_policy` below. Wiring one of the three existing engines to consume
an *active* `PolicyVersion` instead of its static bundled rule file is a
real, honestly-flagged follow-up - the same "flag the gap, do not paper
over it" posture `investigation_service._resolve_fixtures_root`'s docstring
already established for a different module.

Mirrors `app.policies.prompt_defense.injection_rules`'s "validate strictly
at load time, never a partial/silent load" shape, and
`app.domain.investigation.assurance`'s "pure aggregation here, I/O in
services/" split for the test-run summary.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.policy_admin.enums import PolicyRuleDecision

_DEFAULT_DECISION = PolicyRuleDecision.ALLOW


class PolicyContentError(ValueError):
    """Raised when imported/edited policy content does not match the DSL's
    shape - fails validation before a draft `PolicyVersion` is ever created,
    never silently accepted and only discovered later at evaluation time."""


class PolicyRule(BaseModel):
    """One named rule: if every key/value pair in `when` matches the facts
    a request is evaluated against, `decision` is produced. Rules are
    evaluated in list order; the first match wins (`evaluate_policy`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=100)
    when: dict[str, str] = Field(min_length=1)
    decision: PolicyRuleDecision


class PolicyDocumentContent(BaseModel):
    """One policy document's parsed, validated content - what a
    `PolicyVersion` row's `content` JSON column deserializes into via
    `parse_policy_content`. `content_version` is the payload's own `version`
    field (informational data the import carried), distinct from the
    `PolicyVersion.version` sequence number `policy_admin_service` assigns -
    the two are allowed to diverge (e.g. re-importing the same upstream
    `version: 1` file a second time still gets its own new sequential
    `PolicyVersion.version`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_id: str = Field(min_length=1, max_length=200)
    content_version: int
    default_decision: PolicyRuleDecision = _DEFAULT_DECISION
    rules: tuple[PolicyRule, ...] = Field(min_length=1)

    @field_validator("rules")
    @classmethod
    def _unique_rule_names(cls, value: tuple[PolicyRule, ...]) -> tuple[PolicyRule, ...]:
        seen: set[str] = set()
        for rule in value:
            if rule.name in seen:
                raise ValueError(f"duplicate rule name: {rule.name!r}")
            seen.add(rule.name)
        return value


def parse_policy_content(raw: object) -> PolicyDocumentContent:
    """Strictly validate and parse raw imported/edited JSON into a
    `PolicyDocumentContent` - the one place this DSL's shape is enforced,
    used identically whether the content comes from a file import or a
    hand-edited draft, so both go through the exact same validation
    `policy_admin_service.import_policy_version` relies on before a draft
    is ever persisted."""
    if not isinstance(raw, dict):
        raise PolicyContentError("policy content must be a JSON object")

    policy_id = raw.get("policy_id")
    if not isinstance(policy_id, str) or not policy_id:
        raise PolicyContentError("policy content must have a non-empty string 'policy_id'")

    content_version = raw.get("version")
    if not isinstance(content_version, int) or isinstance(content_version, bool):
        raise PolicyContentError("policy content must have an integer 'version'")

    default_decision_raw = raw.get("default_decision")
    if default_decision_raw is None:
        default_decision = _DEFAULT_DECISION
    else:
        default_decision = _coerce_decision(default_decision_raw, "default_decision")

    raw_rules = raw.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise PolicyContentError("policy content must have a non-empty 'rules' list")

    rules: list[PolicyRule] = []
    for index, entry in enumerate(raw_rules):
        rules.append(_parse_rule(entry, index))

    try:
        return PolicyDocumentContent(
            policy_id=policy_id,
            content_version=content_version,
            default_decision=default_decision,
            rules=tuple(rules),
        )
    except ValueError as exc:
        raise PolicyContentError(str(exc)) from exc


def _coerce_decision(value: object, field_label: str) -> PolicyRuleDecision:
    if not isinstance(value, str) or not value:
        raise PolicyContentError(f"{field_label} must be a non-empty string")
    try:
        return PolicyRuleDecision(value.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(member.value for member in PolicyRuleDecision)
        raise PolicyContentError(
            f"{field_label} {value!r} must be one of (case-insensitive): {allowed}"
        ) from exc


def _parse_rule(entry: object, index: int) -> PolicyRule:
    if not isinstance(entry, dict):
        raise PolicyContentError(f"rules[{index}] must be an object")

    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise PolicyContentError(f"rules[{index}] needs a non-empty string 'name'")

    when = entry.get("when")
    if not isinstance(when, dict) or not when:
        raise PolicyContentError(f"rules[{index}] ({name!r}) needs a non-empty 'when' object")
    for key, value in when.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise PolicyContentError(
                f"rules[{index}] ({name!r}) 'when' keys and values must all be strings"
            )

    decision = _coerce_decision(entry.get("decision"), f"rules[{index}] ({name!r}) decision")

    return PolicyRule(name=name, when=dict(when), decision=decision)


class PolicyEvaluationResult(BaseModel):
    """The outcome of evaluating one fact-set against one policy document -
    which decision, and (if any) which named rule produced it. `matched_rule
    is None` means no rule matched and `decision` is the document's
    `default_decision`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: PolicyRuleDecision
    matched_rule: str | None


def evaluate_policy(
    content: PolicyDocumentContent, facts: dict[str, str]
) -> PolicyEvaluationResult:
    """Evaluate `facts` against `content`'s rules in order; the first rule
    whose entire `when` mapping is satisfied by `facts` wins (exact-match
    subset, not a superset or fuzzy match). Falls back to
    `content.default_decision` if no rule matches - a policy document
    always produces a decision, never "no decision"."""
    for rule in content.rules:
        if all(facts.get(key) == value for key, value in rule.when.items()):
            return PolicyEvaluationResult(decision=rule.decision, matched_rule=rule.name)
    return PolicyEvaluationResult(decision=content.default_decision, matched_rule=None)


class PolicyChangePreview(BaseModel):
    """A rule-level diff between a candidate (draft/import) version's
    content and the policy_id's currently active version's content (`None`
    if the policy_id has never been activated before) - the "change
    preview" the task's evidence requirement names."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    added_rules: tuple[str, ...]
    removed_rules: tuple[str, ...]
    changed_rules: tuple[str, ...]
    default_decision_changed: bool


def diff_policy_contents(
    old: PolicyDocumentContent | None, new: PolicyDocumentContent
) -> PolicyChangePreview:
    """Pure rule-level diff. With no prior active version (`old is None`),
    every one of `new`'s rules is reported as added and
    `default_decision_changed` is `False` - there is nothing to compare the
    default against yet, so "changed" would be a meaningless claim."""
    if old is None:
        return PolicyChangePreview(
            added_rules=tuple(rule.name for rule in new.rules),
            removed_rules=(),
            changed_rules=(),
            default_decision_changed=False,
        )

    old_by_name = {rule.name: rule for rule in old.rules}
    new_by_name = {rule.name: rule for rule in new.rules}

    added = tuple(name for name in new_by_name if name not in old_by_name)
    removed = tuple(name for name in old_by_name if name not in new_by_name)
    changed = tuple(
        name
        for name in new_by_name
        if name in old_by_name
        and (
            old_by_name[name].when != new_by_name[name].when
            or old_by_name[name].decision != new_by_name[name].decision
        )
    )

    return PolicyChangePreview(
        added_rules=added,
        removed_rules=removed,
        changed_rules=changed,
        default_decision_changed=old.default_decision != new.default_decision,
    )


class PolicyTestCase(BaseModel):
    """One dry-run regression case: a named fact-set and the decision the
    candidate content is expected to produce for it - the "tests" step the
    task's wording names, run before a draft is published."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=200)
    facts: dict[str, str]
    expected_decision: PolicyRuleDecision


class PolicyTestCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    expected_decision: PolicyRuleDecision
    actual_decision: PolicyRuleDecision
    matched_rule: str | None
    passed: bool


class PolicyTestRunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total_cases: int
    passed_cases: int
    failed_cases: int
    results: tuple[PolicyTestCaseResult, ...]


def run_policy_tests(
    content: PolicyDocumentContent, cases: list[PolicyTestCase]
) -> PolicyTestRunSummary:
    """Pure dry-run: evaluate every case's facts against `content` and
    compare to its expected decision. Mirrors
    `app.domain.investigation.assurance.summarize_assurance_run`'s
    pass/fail aggregation shape for a different kind of case."""
    results: list[PolicyTestCaseResult] = []
    for case in cases:
        outcome = evaluate_policy(content, case.facts)
        results.append(
            PolicyTestCaseResult(
                name=case.name,
                expected_decision=case.expected_decision,
                actual_decision=outcome.decision,
                matched_rule=outcome.matched_rule,
                passed=outcome.decision == case.expected_decision,
            )
        )
    passed = sum(1 for result in results if result.passed)
    return PolicyTestRunSummary(
        total_cases=len(results),
        passed_cases=passed,
        failed_cases=len(results) - passed,
        results=tuple(results),
    )


__all__ = [
    "PolicyChangePreview",
    "PolicyContentError",
    "PolicyDocumentContent",
    "PolicyEvaluationResult",
    "PolicyRule",
    "PolicyTestCase",
    "PolicyTestCaseResult",
    "PolicyTestRunSummary",
    "diff_policy_contents",
    "evaluate_policy",
    "parse_policy_content",
    "run_policy_tests",
]
