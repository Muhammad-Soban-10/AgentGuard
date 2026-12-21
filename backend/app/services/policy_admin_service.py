"""Policy administration orchestration (AG-T081; ADR-0001's
`app/services/<module>_service.py`).

`import_policy_version`/`activate_policy_version` are this module's own
persistence logic; `run_policy_version_tests` is where the fixture corpus
(`fixtures/policies/assurance_cases.json`) is loaded from disk and run
against the pure `rule_dsl.evaluate_policy` - the same "I/O here, pure
domain functions in `domain/`" split `investigation_service.
run_assurance_suite` already established for a different module.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.policy_admin.enums import PolicyVersionStatus
from app.domain.policy_admin.models import PolicyVersion
from app.domain.policy_admin.rule_dsl import (
    PolicyChangePreview,
    PolicyDocumentContent,
    PolicyEvaluationResult,
    PolicyTestCase,
    PolicyTestRunSummary,
    diff_policy_contents,
    evaluate_policy,
    parse_policy_content,
    run_policy_tests,
)
from app.repositories.policy_admin_repository import PolicyVersionRepository


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PolicyVersionNotFoundError(ValueError):
    """Raised when a policy version referenced by id, or by
    `(policy_id, version)`, does not exist in the caller's organization."""


class PolicyVersionNotActivatableError(ValueError):
    """Raised by `activate_policy_version` when the target version is
    already `ACTIVE` - activating an already-active version is a no-op
    request, not a meaningful publish or rollback, so it is rejected rather
    than silently succeeding."""


class NoActivePolicyError(ValueError):
    """Raised by `evaluate_active_policy` when `policy_id` has no `ACTIVE`
    version yet - there is nothing to evaluate against."""


def _resolve_fixtures_root() -> Path:
    """Mirrors `investigation_service._resolve_fixtures_root` exactly (same
    two-candidate-ancestor search, same documented Docker-build-context gap
    for a hypothetical deploy image) - duplicated rather than imported so
    this module does not take on an inter-module dependency on
    `investigation_service` just for a five-line path lookup."""
    here = Path(__file__).resolve()
    for ancestor in (here.parents[2], here.parents[3]):
        candidate = ancestor / "fixtures"
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("could not locate the fixtures/ directory from policy_admin_service")


def _content_from_row(row: PolicyVersion) -> PolicyDocumentContent:
    """Every persisted `PolicyVersion.content` JSON blob was validated by
    `parse_policy_content` before it was ever written (`import_policy_
    version`), so re-parsing it here can never raise `PolicyContentError` in
    practice - this just restores the typed pure-domain object from the
    row's raw JSON for `evaluate_policy`/`diff_policy_contents` to use."""
    return parse_policy_content(row.content)


def load_default_test_cases(policy_id: str) -> list[PolicyTestCase]:
    """Load `fixtures/policies/assurance_cases.json`'s cases for
    `policy_id` (empty list if the corpus has none for it) - the default
    `run_policy_version_tests` dry-run regression suite when a caller does
    not supply its own cases."""
    corpus_path = _resolve_fixtures_root() / "policies" / "assurance_cases.json"
    raw = json.loads(corpus_path.read_text(encoding="utf-8"))
    policies = raw.get("policies", {})
    entries = policies.get(policy_id, [])
    return [
        PolicyTestCase(
            name=entry["case_id"],
            facts=entry["facts"],
            expected_decision=entry["expected_decision"],
        )
        for entry in entries
    ]


def import_policy_version(
    session: Session,
    scope: OrganizationScope,
    *,
    policy_id: str,
    content: dict[str, object],
    source: str,
    created_by: str,
    change_summary: str | None = None,
) -> PolicyVersion:
    """Validate `content` against the DSL (`parse_policy_content` - raises
    `PolicyContentError`, mapped to 422 at the API layer, on any shape
    problem) and persist it as a new `DRAFT` version, one past the highest
    existing version number for `policy_id` in this organization."""
    parse_policy_content(content)  # validate before persisting anything

    repo = PolicyVersionRepository(session, scope)
    next_version = repo.max_version_number(policy_id) + 1
    row = PolicyVersion(
        policy_id=policy_id,
        version=next_version,
        content=content,
        status=PolicyVersionStatus.DRAFT.value,
        source=source,
        change_summary=change_summary,
        created_by=created_by,
    )
    return repo.add(row)


def get_policy_version(
    session: Session, scope: OrganizationScope, version_id: object
) -> PolicyVersion:
    repo = PolicyVersionRepository(session, scope)
    row = repo.get(version_id)
    if row is None:
        raise PolicyVersionNotFoundError(f"policy version {version_id} not found")
    return row


def list_policy_versions(
    session: Session, scope: OrganizationScope, policy_id: str
) -> list[PolicyVersion]:
    return PolicyVersionRepository(session, scope).list_versions_for_policy(policy_id)


def list_known_policy_ids(session: Session, scope: OrganizationScope) -> list[str]:
    return PolicyVersionRepository(session, scope).list_known_policy_ids()


def get_active_policy_version(
    session: Session, scope: OrganizationScope, policy_id: str
) -> PolicyVersion | None:
    return PolicyVersionRepository(session, scope).get_active(policy_id)


def preview_change(
    session: Session, scope: OrganizationScope, version_id: object
) -> PolicyChangePreview:
    """Diff a candidate version's content against its `policy_id`'s
    currently `ACTIVE` version (`None` if never activated before)."""
    candidate = get_policy_version(session, scope, version_id)
    repo = PolicyVersionRepository(session, scope)
    active = repo.get_active(candidate.policy_id)
    old_content = _content_from_row(active) if active is not None else None
    new_content = _content_from_row(candidate)
    return diff_policy_contents(old_content, new_content)


def run_policy_version_tests(
    session: Session,
    scope: OrganizationScope,
    version_id: object,
    *,
    cases: list[PolicyTestCase] | None = None,
) -> PolicyTestRunSummary:
    """Dry-run `version_id`'s content against `cases` (or, if omitted, the
    fixture corpus for its `policy_id`), and persist the resulting summary
    onto the row (`test_summary`) so a later read does not need to re-run
    it. An empty case list (no cases supplied and the corpus has none for
    this `policy_id`) is a valid, if unhelpful, zero-case summary - it is
    not an error, since not every imported `policy_id` is required to have
    a fixture corpus entry."""
    row = get_policy_version(session, scope, version_id)
    content = _content_from_row(row)
    effective_cases = cases if cases is not None else load_default_test_cases(row.policy_id)
    summary = run_policy_tests(content, effective_cases)
    row.test_summary = summary.model_dump(mode="json")
    PolicyVersionRepository(session, scope).save(row)
    return summary


def activate_policy_version(
    session: Session, scope: OrganizationScope, *, policy_id: str, version: int
) -> PolicyVersion:
    """Publish (a `DRAFT`) or roll back (to an old `ARCHIVED`) version - the
    same operation either way: archive whatever is currently `ACTIVE` for
    `policy_id` (if anything), then activate the target. Rejects
    re-activating a version that is already `ACTIVE` (`PolicyVersionNot
    ActivatableError`) since that is not a meaningful publish or rollback."""
    repo = PolicyVersionRepository(session, scope)
    target = repo.get_version(policy_id, version)
    if target is None:
        raise PolicyVersionNotFoundError(
            f"policy {policy_id!r} has no version {version} in this organization"
        )
    if target.status == PolicyVersionStatus.ACTIVE.value:
        raise PolicyVersionNotActivatableError(
            f"policy {policy_id!r} version {version} is already active"
        )

    currently_active = repo.get_active(policy_id)
    if currently_active is not None:
        currently_active.status = PolicyVersionStatus.ARCHIVED.value
        repo.save(currently_active)

    target.status = PolicyVersionStatus.ACTIVE.value
    target.activated_at = _utcnow()
    return repo.save(target)


def evaluate_active_policy(
    session: Session, scope: OrganizationScope, *, policy_id: str, facts: dict[str, str]
) -> PolicyEvaluationResult:
    """Evaluate `facts` against `policy_id`'s currently `ACTIVE` version -
    raises `NoActivePolicyError` if it has never been published. This is
    the function the "publish/rollback E2E" proves: a decision this
    function returns changes the moment a new version is activated, and
    reverts the moment an old version is reactivated."""
    active = get_active_policy_version(session, scope, policy_id)
    if active is None:
        raise NoActivePolicyError(f"policy {policy_id!r} has no active version")
    return evaluate_policy(_content_from_row(active), facts)


__all__ = [
    "NoActivePolicyError",
    "PolicyVersionNotActivatableError",
    "PolicyVersionNotFoundError",
    "activate_policy_version",
    "evaluate_active_policy",
    "get_active_policy_version",
    "get_policy_version",
    "import_policy_version",
    "list_known_policy_ids",
    "list_policy_versions",
    "load_default_test_cases",
    "preview_change",
    "run_policy_version_tests",
]
