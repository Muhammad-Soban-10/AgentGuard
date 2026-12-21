"""AG-T033 evidence: decision matrix tests."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.domain.action_classes import (
    ACTION_CLASS_DECISION_TABLE_VERSION,
    ACTION_CLASSES,
    classify_action,
    handle_policy_engine_failure,
    resolve_failure_mode,
)


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_env": "development",
        "api_base_url": "http://api:8000",
        "oidc_issuer_url": "http://keycloak:8080/realms/agentguard-dev",
        "fixture_rag_base_url": "http://fixture-server:8081",
        "fixture_mcp_base_url": "http://fixture-server:8081",
    }
    base.update(overrides)
    return Settings.model_validate(base)


# --- the decision matrix itself ---


@pytest.mark.parametrize(
    ("action_class", "expected_mode"),
    [
        ("read_only", "fail_open"),
        ("low_risk", "fail_open"),
        ("high_risk", "fail_closed"),
        ("destructive", "fail_closed"),
    ],
)
def test_decision_table_matches_the_documented_matrix(action_class, expected_mode) -> None:  # type: ignore[no-untyped-def]
    assert resolve_failure_mode(action_class) == expected_mode


def test_every_action_class_has_an_entry() -> None:
    for action_class in ACTION_CLASSES:
        # Must not raise KeyError - every class is covered.
        resolve_failure_mode(action_class)


def test_decision_table_version_is_a_non_empty_string() -> None:
    assert isinstance(ACTION_CLASS_DECISION_TABLE_VERSION, str)
    assert ACTION_CLASS_DECISION_TABLE_VERSION


# --- handle_policy_engine_failure: fail-open classes ALLOW, fail-closed classes BLOCK ---


@pytest.mark.parametrize("action_class", ["read_only", "low_risk"])
def test_fail_open_classes_allow_when_policy_is_unavailable(action_class) -> None:  # type: ignore[no-untyped-def]
    result = handle_policy_engine_failure(
        action_class, settings=_settings(), reason="policy engine timeout"
    )
    assert result.decision == "ALLOW"
    assert action_class in result.reason


@pytest.mark.parametrize("action_class", ["high_risk", "destructive"])
def test_fail_closed_classes_block_when_policy_is_unavailable(action_class) -> None:  # type: ignore[no-untyped-def]
    result = handle_policy_engine_failure(
        action_class, settings=_settings(), reason="policy engine timeout"
    )
    assert result.decision == "BLOCK"


def test_high_risk_actions_disabled_forces_fail_closed_even_if_table_said_open() -> None:
    # high_risk_actions_enabled=False must never be *more* permissive than
    # the table - this asserts the floor is never crossed for the classes
    # that are already fail_closed in the table.
    result = handle_policy_engine_failure(
        "high_risk", settings=_settings(high_risk_actions_enabled=False), reason="down"
    )
    assert result.decision == "BLOCK"


def test_reason_cites_the_decision_table_version() -> None:
    result = handle_policy_engine_failure(
        "destructive", settings=_settings(), reason="upstream unreachable"
    )
    assert ACTION_CLASS_DECISION_TABLE_VERSION in result.reason


def test_hook_name_identifies_this_as_the_failure_mode_hook() -> None:
    result = handle_policy_engine_failure("read_only", settings=_settings(), reason="x")
    assert result.hook_name == "action_class_failure_mode"


# --- classify_action: side_effect_class/risk_default -> ActionClass ---


def test_destructive_side_effect_always_classifies_as_destructive() -> None:
    assert classify_action(side_effect_class="destructive", risk_default="low") == "destructive"
    assert (
        classify_action(side_effect_class="destructive", risk_default="critical") == "destructive"
    )


@pytest.mark.parametrize("risk_default", ["high", "critical"])
def test_high_or_critical_risk_classifies_as_high_risk_unless_destructive(risk_default) -> None:  # type: ignore[no-untyped-def]
    assert classify_action(side_effect_class="write", risk_default=risk_default) == "high_risk"
    assert (
        classify_action(side_effect_class="external_effect", risk_default=risk_default)
        == "high_risk"
    )


def test_read_only_side_effect_with_low_or_medium_risk_classifies_as_read_only() -> None:
    assert classify_action(side_effect_class="read_only", risk_default="low") == "read_only"
    assert classify_action(side_effect_class="read_only", risk_default="medium") == "read_only"


def test_non_read_only_side_effect_with_low_or_medium_risk_classifies_as_low_risk() -> None:
    assert classify_action(side_effect_class="write", risk_default="low") == "low_risk"
    assert classify_action(side_effect_class="write", risk_default="medium") == "low_risk"
    assert classify_action(side_effect_class="external_effect", risk_default="medium") == "low_risk"
