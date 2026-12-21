"""AG-T055-T058 evidence: `authorize_tool_action` end-to-end.

Ties canonical-request building (T055), classification (T056), policy
evaluation (T057), and reason/obligation explainability (T058) together
through the one real service call, the same "run the actual pipeline, not
a re-statement of any one stage's own tests" pattern
`test_prompt_rag_acceptance_corpus.py` (AG-T046) already established for
the prompt/RAG module.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import DataClass, SideEffectClass
from app.domain.tool_authorization.canonical_request import canonicalize_arguments
from app.domain.tool_authorization.enums import Obligation, PolicyAction, TargetClass
from app.services.tool_authorization_service import authorize_tool_action, create_risk_profile


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def test_a_read_only_benign_call_with_no_risk_profile_is_allowed(sqlite_session: Session) -> None:
    scope = _scope()
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-1",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/report.csv",
        arguments={"mode": "read"},
        side_effect_class=SideEffectClass.READ_ONLY,
    )

    assert outcome.decision.action == PolicyAction.ALLOW
    assert outcome.obligations == []
    assert outcome.human_reasons  # at least the side-effect-class reason


def test_an_unprofiled_destructive_tool_defaults_to_the_conservative_assumption(
    sqlite_session: Session,
) -> None:
    """No `ToolRiskProfile` exists yet for this tool - `authorize_tool_action`
    must assume non-reversible (the conservative default), never
    reversible."""
    scope = _scope()
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-2",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/purge",
        arguments={},
        side_effect_class=SideEffectClass.DESTRUCTIVE,
    )

    assert outcome.decision.action == PolicyAction.APPROVAL
    assert "risk:irreversible" in outcome.decision.reason_codes


def test_a_profiled_reversible_destructive_tool_gets_sandboxed_not_blocked(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    create_risk_profile(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        target_class=TargetClass.FILESYSTEM,
        data_classes_accessed=[DataClass.INTERNAL.value],
        reversible=True,
        default_obligations=[],
    )

    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-3",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=tool_id,
        target="/workspace/recycle_bin",
        arguments={},
        side_effect_class=SideEffectClass.DESTRUCTIVE,
    )

    assert outcome.decision.action == PolicyAction.SANDBOX
    assert Obligation.SANDBOX_EXECUTION.value in outcome.obligations


def test_a_financial_tools_default_obligation_survives_onto_an_allow_decision(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    create_risk_profile(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        target_class=TargetClass.FINANCIAL,
        data_classes_accessed=[DataClass.CONFIDENTIAL.value],
        reversible=True,
        default_obligations=[Obligation.NOTIFY_OWNER.value],
    )

    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-4",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=tool_id,
        target="account-balance",
        arguments={"account": "12345"},
        side_effect_class=SideEffectClass.READ_ONLY,
    )

    assert outcome.decision.action == PolicyAction.ALLOW
    assert outcome.obligations == [Obligation.NOTIFY_OWNER.value]


def test_a_sensitive_argument_value_is_reflected_in_the_classification_and_obligations(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-5",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="send_email",
        arguments={"to": "alex@example.test"},
        side_effect_class=SideEffectClass.WRITE,
    )

    assert outcome.classification.contains_sensitive_value is True
    assert outcome.decision.action == PolicyAction.MODIFY
    assert Obligation.REDACT_OUTPUT.value in outcome.obligations
    assert any("sensitive value" in reason for reason in outcome.human_reasons)


def test_the_request_arguments_digest_matches_a_fresh_canonicalization(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    arguments: dict[str, object] = {"path": "/workspace/report.csv"}
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-6",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=uuid.uuid4(),
        target="/workspace/report.csv",
        arguments=arguments,
        side_effect_class=SideEffectClass.READ_ONLY,
    )

    assert outcome.request.arguments_digest == canonicalize_arguments(arguments)
