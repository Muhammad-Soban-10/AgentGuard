"""AG-T057 evidence: policy table tests and version pinning.

`evaluate_tool_policy`'s baseline table is exercised for every
`(side_effect_class, reversible)` combination, then each classification
signal is checked to escalate - never de-escalate - the baseline
decision, mirroring `app.domain.prompt_defense.conflict_resolution`'s own
escalation-only test shape for a different module. `POLICY_ENGINE_VERSION`
is pinned so a future rule change is a visible version bump in this test,
not a silent behavior change.
"""

from __future__ import annotations

import pytest

from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.classification import TargetClassification
from app.domain.tool_authorization.enums import PolicyAction
from app.domain.tool_authorization.policy_engine import (
    POLICY_ENGINE_VERSION,
    evaluate_tool_policy,
)


def test_policy_engine_version_is_pinned() -> None:
    """A version bump here must be a deliberate test update, never an
    accidental side effect of an unrelated change."""
    assert POLICY_ENGINE_VERSION == "1"


def _benign_classification() -> TargetClassification:
    return TargetClassification(
        ruleset_version="1",
        contains_sensitive_value=False,
        external_destination=False,
        impact_indicators=[],
    )


@pytest.mark.parametrize(
    ("side_effect_class", "reversible", "expected_action"),
    [
        (SideEffectClass.READ_ONLY, True, PolicyAction.ALLOW),
        (SideEffectClass.READ_ONLY, False, PolicyAction.ALLOW),
        (SideEffectClass.WRITE, True, PolicyAction.ALLOW),
        (SideEffectClass.WRITE, False, PolicyAction.MODIFY),
        (SideEffectClass.DESTRUCTIVE, True, PolicyAction.SANDBOX),
        (SideEffectClass.DESTRUCTIVE, False, PolicyAction.APPROVAL),
        (SideEffectClass.EXTERNAL_EFFECT, True, PolicyAction.APPROVAL),
        (SideEffectClass.EXTERNAL_EFFECT, False, PolicyAction.BLOCK),
    ],
)
def test_baseline_table_with_a_fully_benign_classification(
    side_effect_class: SideEffectClass, reversible: bool, expected_action: PolicyAction
) -> None:
    decision = evaluate_tool_policy(
        side_effect_class=side_effect_class,
        reversible=reversible,
        classification=_benign_classification(),
    )
    assert decision.action == expected_action
    assert decision.policy_version == POLICY_ENGINE_VERSION


def test_a_sensitive_value_escalates_an_allow_baseline_to_modify() -> None:
    classification = TargetClassification(
        ruleset_version="1",
        contains_sensitive_value=True,
        external_destination=False,
        impact_indicators=[],
    )
    decision = evaluate_tool_policy(
        side_effect_class=SideEffectClass.READ_ONLY,
        reversible=True,
        classification=classification,
    )
    assert decision.action == PolicyAction.MODIFY
    assert "classification:sensitive_value" in decision.reason_codes


def test_an_impact_indicator_escalates_at_least_to_approval() -> None:
    classification = TargetClassification(
        ruleset_version="1",
        contains_sensitive_value=False,
        external_destination=False,
        impact_indicators=["delete"],
    )
    decision = evaluate_tool_policy(
        side_effect_class=SideEffectClass.WRITE,
        reversible=True,
        classification=classification,
    )
    assert decision.action == PolicyAction.APPROVAL
    assert "classification:impact_indicator:delete" in decision.reason_codes


def test_an_impact_indicator_never_de_escalates_an_already_higher_baseline() -> None:
    """Escalation-only: a destructive, irreversible tool is already at
    `approval`; an impact keyword must not move it *down* to a lower
    rank, and must not move it further since `approval` already outranks
    the escalation target for this signal."""
    classification = TargetClassification(
        ruleset_version="1",
        contains_sensitive_value=False,
        external_destination=False,
        impact_indicators=["delete"],
    )
    decision = evaluate_tool_policy(
        side_effect_class=SideEffectClass.EXTERNAL_EFFECT,
        reversible=False,
        classification=classification,
    )
    assert decision.action == PolicyAction.BLOCK


def test_external_destination_escalates_a_modify_baseline_to_approval() -> None:
    classification = TargetClassification(
        ruleset_version="1",
        contains_sensitive_value=False,
        external_destination=True,
        impact_indicators=[],
    )
    decision = evaluate_tool_policy(
        side_effect_class=SideEffectClass.WRITE,
        reversible=False,
        classification=classification,
    )
    assert decision.action == PolicyAction.APPROVAL
    assert "classification:external_destination" in decision.reason_codes


def test_reason_codes_always_include_the_side_effect_class() -> None:
    decision = evaluate_tool_policy(
        side_effect_class=SideEffectClass.DESTRUCTIVE,
        reversible=True,
        classification=_benign_classification(),
    )
    assert "risk:side_effect:destructive" in decision.reason_codes
    assert "risk:irreversible" not in decision.reason_codes


def test_reason_codes_flag_irreversibility_separately() -> None:
    decision = evaluate_tool_policy(
        side_effect_class=SideEffectClass.DESTRUCTIVE,
        reversible=False,
        classification=_benign_classification(),
    )
    assert "risk:irreversible" in decision.reason_codes
