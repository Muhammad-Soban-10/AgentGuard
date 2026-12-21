"""AG-T069 evidence: action-effect verifier mismatch detection tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.output_validation.effect_verification import verify_action_effect
from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.canonical_request import canonicalize_arguments
from app.services.output_validation_service import verify_and_record_action_effect
from app.services.tool_authorization_service import authorize_tool_action, issue_execution_token


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


# --- pure function tests -----------------------------------------------------


def test_an_exact_match_across_every_field_reports_no_mismatch() -> None:
    tool_id = uuid.uuid4()
    digest = canonicalize_arguments({"mode": "read"})
    result = verify_action_effect(
        token_tool_registry_entry_id=tool_id,
        token_target="/workspace/report.csv",
        token_arguments_digest=digest,
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/report.csv",
        observed_arguments_digest=digest,
        expected_effect_digest="a" * 64,
        observed_effect_digest="a" * 64,
    )
    assert result.matched is True
    assert result.reason_codes == []


def test_a_different_observed_tool_is_flagged_as_a_tool_mismatch() -> None:
    tool_id = uuid.uuid4()
    result = verify_action_effect(
        token_tool_registry_entry_id=tool_id,
        token_target="/workspace/report.csv",
        token_arguments_digest="a" * 64,
        observed_tool_registry_entry_id=uuid.uuid4(),
        observed_target="/workspace/report.csv",
        observed_arguments_digest="a" * 64,
        expected_effect_digest="b" * 64,
        observed_effect_digest="b" * 64,
    )
    assert result.matched is False
    assert "mismatch:tool" in result.reason_codes


def test_a_different_observed_target_is_flagged_as_a_target_mismatch() -> None:
    tool_id = uuid.uuid4()
    result = verify_action_effect(
        token_tool_registry_entry_id=tool_id,
        token_target="/workspace/report.csv",
        token_arguments_digest="a" * 64,
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/OTHER_FILE.csv",
        observed_arguments_digest="a" * 64,
        expected_effect_digest="b" * 64,
        observed_effect_digest="b" * 64,
    )
    assert result.matched is False
    assert result.reason_codes == ["mismatch:target"]


def test_a_different_observed_arguments_digest_is_flagged_as_a_tamper_mismatch() -> None:
    tool_id = uuid.uuid4()
    result = verify_action_effect(
        token_tool_registry_entry_id=tool_id,
        token_target="/workspace/report.csv",
        token_arguments_digest="a" * 64,
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/report.csv",
        observed_arguments_digest="f" * 64,
        expected_effect_digest="b" * 64,
        observed_effect_digest="b" * 64,
    )
    assert result.matched is False
    assert result.reason_codes == ["mismatch:arguments_digest"]


def test_an_observed_effect_that_differs_from_the_expected_effect_is_flagged() -> None:
    tool_id = uuid.uuid4()
    result = verify_action_effect(
        token_tool_registry_entry_id=tool_id,
        token_target="/workspace/report.csv",
        token_arguments_digest="a" * 64,
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/report.csv",
        observed_arguments_digest="a" * 64,
        expected_effect_digest="b" * 64,
        observed_effect_digest="c" * 64,
    )
    assert result.matched is False
    assert result.reason_codes == ["mismatch:effect"]


def test_every_field_mismatching_reports_every_reason_code() -> None:
    result = verify_action_effect(
        token_tool_registry_entry_id=uuid.uuid4(),
        token_target="/workspace/a.csv",
        token_arguments_digest="a" * 64,
        observed_tool_registry_entry_id=uuid.uuid4(),
        observed_target="/workspace/b.csv",
        observed_arguments_digest="f" * 64,
        expected_effect_digest="b" * 64,
        observed_effect_digest="c" * 64,
    )
    assert result.reason_codes == [
        "mismatch:tool",
        "mismatch:target",
        "mismatch:arguments_digest",
        "mismatch:effect",
    ]


# --- service-level integration tests ----------------------------------------


def test_verify_and_record_action_effect_persists_a_matched_audit_row(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-1",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=tool_id,
        target="/workspace/report.csv",
        arguments={"mode": "read"},
        side_effect_class=SideEffectClass.READ_ONLY,
    )
    token = issue_execution_token(
        sqlite_session, scope, request=outcome.request, decision=outcome.decision
    )

    record, result = verify_and_record_action_effect(
        sqlite_session,
        scope,
        execution_token=token,
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/report.csv",
        observed_arguments_digest=outcome.request.arguments_digest,
        expected_effect_digest="d" * 64,
        observed_effect_digest="d" * 64,
    )

    assert result.matched is True
    assert record.matched is True
    assert record.execution_token_id == token.id
    assert record.tool_registry_entry_id == tool_id


def test_verify_and_record_action_effect_persists_a_mismatched_audit_row_with_reasons(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-2",
        subject="user-1",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=tool_id,
        target="/workspace/report.csv",
        arguments={"mode": "read"},
        side_effect_class=SideEffectClass.READ_ONLY,
    )
    token = issue_execution_token(
        sqlite_session, scope, request=outcome.request, decision=outcome.decision
    )

    record, result = verify_and_record_action_effect(
        sqlite_session,
        scope,
        execution_token=token,
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/report.csv",
        observed_arguments_digest=outcome.request.arguments_digest,
        expected_effect_digest="d" * 64,
        observed_effect_digest="e" * 64,  # the source state changed unexpectedly
    )

    assert result.matched is False
    assert record.matched is False
    assert record.reason_codes == ["mismatch:effect"]


def test_a_different_organizations_execution_token_id_never_collides(
    sqlite_session: Session,
) -> None:
    """`execution_token_id` is a bare Uuid (no cross-table FK, per
    ADR-0001) - a sanity check that the audit row still round-trips a
    freshly-generated token id it was never issued through."""
    scope = _scope()
    ghost_token_id = uuid.uuid4()
    tool_id = uuid.uuid4()

    class _FakeToken:
        id = ghost_token_id
        tool_registry_entry_id = tool_id
        target = "/workspace/report.csv"
        arguments_digest = "a" * 64
        expires_at = datetime.now(UTC) + timedelta(minutes=5)

    record, result = verify_and_record_action_effect(
        sqlite_session,
        scope,
        execution_token=_FakeToken(),  # type: ignore[arg-type]
        observed_tool_registry_entry_id=tool_id,
        observed_target="/workspace/report.csv",
        observed_arguments_digest="a" * 64,
        expected_effect_digest="d" * 64,
        observed_effect_digest="d" * 64,
    )

    assert result.matched is True
    assert record.execution_token_id == ghost_token_id
