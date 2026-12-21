"""AG-T081 evidence (service layer): versioned import, change preview,
dry-run tests, and the publish/rollback activation workflow - against a
real (SQLite) database session, not mocks.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.policy_admin.enums import PolicyRuleDecision, PolicyVersionStatus
from app.domain.policy_admin.rule_dsl import PolicyContentError, PolicyTestCase
from app.services.policy_admin_service import (
    NoActivePolicyError,
    PolicyVersionNotActivatableError,
    PolicyVersionNotFoundError,
    activate_policy_version,
    evaluate_active_policy,
    get_active_policy_version,
    get_policy_version,
    import_policy_version,
    list_known_policy_ids,
    list_policy_versions,
    load_default_test_cases,
    preview_change,
    run_policy_version_tests,
)

_DEMO_CONTENT_V1: dict[str, object] = {
    "policy_id": "demo-policy",
    "version": 1,
    "rules": [
        {
            "name": "read-only-tools",
            "when": {"side_effect_class": "read_only"},
            "decision": "ALLOW",
        },
        {
            "name": "high-risk-tools",
            "when": {"side_effect_class": "high_risk"},
            "decision": "REQUIRE_APPROVAL",
        },
    ],
}


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def test_import_assigns_sequential_version_numbers_per_policy_id(sqlite_session: Session) -> None:
    scope = _scope()

    v1 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    v2 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="manual",
        created_by="tester",
    )

    assert v1.version == 1
    assert v2.version == 2
    assert v1.status == PolicyVersionStatus.DRAFT.value


def test_import_rejects_malformed_content_without_persisting_anything(
    sqlite_session: Session,
) -> None:
    scope = _scope()

    with pytest.raises(PolicyContentError):
        import_policy_version(
            sqlite_session,
            scope,
            policy_id="demo-policy",
            content={"policy_id": "demo-policy", "version": 1, "rules": []},
            source="import",
            created_by="tester",
        )

    assert list_policy_versions(sqlite_session, scope, "demo-policy") == []


def test_get_policy_version_raises_for_an_unknown_id(sqlite_session: Session) -> None:
    with pytest.raises(PolicyVersionNotFoundError):
        get_policy_version(sqlite_session, _scope(), uuid.uuid4())


def test_list_known_policy_ids_returns_every_distinct_policy_id_imported(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    import_policy_version(
        sqlite_session,
        scope,
        policy_id="policy-a",
        content=_with_policy_id("policy-a"),
        source="import",
        created_by="tester",
    )
    import_policy_version(
        sqlite_session,
        scope,
        policy_id="policy-b",
        content=_with_policy_id("policy-b"),
        source="import",
        created_by="tester",
    )

    assert set(list_known_policy_ids(sqlite_session, scope)) == {"policy-a", "policy-b"}


def _with_policy_id(policy_id: str) -> dict[str, object]:
    content = dict(_DEMO_CONTENT_V1)
    content["policy_id"] = policy_id
    return content


def test_preview_change_with_no_prior_active_version_reports_every_rule_as_added(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    draft = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )

    preview = preview_change(sqlite_session, scope, draft.id)

    assert set(preview.added_rules) == {"read-only-tools", "high-risk-tools"}
    assert preview.removed_rules == ()


def test_preview_change_diffs_against_the_currently_active_version(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    v1 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)

    v2_content = dict(_DEMO_CONTENT_V1)
    v2_content["rules"] = [
        {
            "name": "read-only-tools",
            "when": {"side_effect_class": "read_only"},
            "decision": "ALLOW",
        },
        {"name": "new-rule", "when": {"x": "y"}, "decision": "BLOCK"},
    ]
    v2 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=v2_content,
        source="manual",
        created_by="tester",
    )

    preview = preview_change(sqlite_session, scope, v2.id)

    assert preview.added_rules == ("new-rule",)
    assert preview.removed_rules == ("high-risk-tools",)


def test_run_policy_version_tests_persists_the_summary_onto_the_row(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    draft = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    cases = [
        PolicyTestCase(
            name="read_only_allowed",
            facts={"side_effect_class": "read_only"},
            expected_decision=PolicyRuleDecision.ALLOW,
        )
    ]

    summary = run_policy_version_tests(sqlite_session, scope, draft.id, cases=cases)

    assert summary.total_cases == 1
    assert summary.passed_cases == 1
    reloaded = get_policy_version(sqlite_session, scope, draft.id)
    assert reloaded.test_summary is not None
    assert reloaded.test_summary["total_cases"] == 1


def test_run_policy_version_tests_falls_back_to_the_fixture_corpus_for_demo_policy(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    draft = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )

    summary = run_policy_version_tests(sqlite_session, scope, draft.id)

    # fixtures/policies/assurance_cases.json ships 4 cases for demo-policy;
    # this draft is missing the "seeded-secret-output" rule, so exactly one
    # (the SECRET-classification case) fails against it.
    assert summary.total_cases == 4
    assert summary.failed_cases == 1


def test_load_default_test_cases_is_empty_for_a_policy_id_with_no_corpus_entry() -> None:
    assert load_default_test_cases("no-such-policy-id") == []


def test_activate_publishes_a_draft_and_archives_the_previous_active_version(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    v1 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    v2 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )

    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)
    activated_v2 = activate_policy_version(
        sqlite_session, scope, policy_id="demo-policy", version=v2.version
    )

    reloaded_v1 = get_policy_version(sqlite_session, scope, v1.id)
    assert reloaded_v1.status == PolicyVersionStatus.ARCHIVED.value
    assert activated_v2.status == PolicyVersionStatus.ACTIVE.value
    active = get_active_policy_version(sqlite_session, scope, "demo-policy")
    assert active is not None
    assert active.id == v2.id


def test_activate_an_unknown_version_raises_not_found(sqlite_session: Session) -> None:
    with pytest.raises(PolicyVersionNotFoundError):
        activate_policy_version(sqlite_session, _scope(), policy_id="demo-policy", version=99)


def test_activate_an_already_active_version_raises(sqlite_session: Session) -> None:
    scope = _scope()
    v1 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)

    with pytest.raises(PolicyVersionNotActivatableError):
        activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)


def test_rollback_is_reactivating_an_archived_version(sqlite_session: Session) -> None:
    scope = _scope()
    v1 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    v2 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)
    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v2.version)

    rolled_back = activate_policy_version(
        sqlite_session, scope, policy_id="demo-policy", version=v1.version
    )

    assert rolled_back.status == PolicyVersionStatus.ACTIVE.value
    reloaded_v2 = get_policy_version(sqlite_session, scope, v2.id)
    assert reloaded_v2.status == PolicyVersionStatus.ARCHIVED.value


def test_evaluate_active_policy_raises_when_nothing_has_ever_been_activated(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )

    with pytest.raises(NoActivePolicyError):
        evaluate_active_policy(sqlite_session, scope, policy_id="demo-policy", facts={})


def test_publish_then_rollback_changes_and_reverts_the_evaluated_decision(
    sqlite_session: Session,
) -> None:
    """The behavioral core of the "Policy publish/rollback E2E" evidence at
    the service layer: publishing a version with a different rule set
    changes what `evaluate_active_policy` returns for the same facts, and
    rolling back to the prior version reverts it - proven here without
    going through HTTP; `test_policy_admin_api.py` proves the same thing
    through the router.
    """
    scope = _scope()
    v1 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=_DEMO_CONTENT_V1,
        source="import",
        created_by="tester",
    )
    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)

    facts = {"side_effect_class": "high_risk"}
    before = evaluate_active_policy(sqlite_session, scope, policy_id="demo-policy", facts=facts)
    assert before.decision == PolicyRuleDecision.REQUIRE_APPROVAL

    v2_content = dict(_DEMO_CONTENT_V1)
    v2_content["rules"] = [
        {
            "name": "high-risk-tools",
            "when": {"side_effect_class": "high_risk"},
            "decision": "BLOCK",
        },
    ]
    v2 = import_policy_version(
        sqlite_session,
        scope,
        policy_id="demo-policy",
        content=v2_content,
        source="manual",
        created_by="tester",
    )
    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v2.version)

    after_publish = evaluate_active_policy(
        sqlite_session, scope, policy_id="demo-policy", facts=facts
    )
    assert after_publish.decision == PolicyRuleDecision.BLOCK

    activate_policy_version(sqlite_session, scope, policy_id="demo-policy", version=v1.version)

    after_rollback = evaluate_active_policy(
        sqlite_session, scope, policy_id="demo-policy", facts=facts
    )
    assert after_rollback.decision == PolicyRuleDecision.REQUIRE_APPROVAL
