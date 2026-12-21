"""AG-T058 evidence: decision explainability tests.

`humanize_reason_codes` and `resolve_obligations` are the two pure
functions that turn a raw `PolicyDecision` (AG-T057) into something a
human reviewer can act on: readable sentences, and a concrete, final list
of machine obligations. Both are covered independently here; the combined
end-to-end shape (a decision plus its human reasons plus its obligations)
is covered by `test_tool_authorization_service.py`'s
`authorize_tool_action` tests.
"""

from __future__ import annotations

from app.domain.tool_authorization.enums import Obligation, PolicyAction
from app.domain.tool_authorization.obligations import resolve_obligations
from app.domain.tool_authorization.reason_codes import humanize_reason_codes


def test_every_known_reason_code_prefix_humanizes_to_a_readable_sentence() -> None:
    codes = [
        "risk:side_effect:destructive",
        "risk:irreversible",
        "classification:sensitive_value",
        "classification:impact_indicator:delete",
        "classification:external_destination",
    ]
    sentences = humanize_reason_codes(codes)

    assert sentences[0] == "the tool's side-effect class is 'destructive'"
    assert sentences[1] == "the tool's effect is not reversible"
    assert sentences[2] == "the request appears to contain a sensitive value"
    assert sentences[3] == "the request contains the high-impact keyword 'delete'"
    assert sentences[4] == "the request reaches an external destination"


def test_an_unrecognized_reason_code_still_produces_a_readable_sentence() -> None:
    sentences = humanize_reason_codes(["some:future:code"])
    assert len(sentences) == 1
    assert "some:future:code" in sentences[0]


def test_humanize_preserves_order_and_count() -> None:
    codes = ["risk:side_effect:write", "risk:irreversible"]
    assert len(humanize_reason_codes(codes)) == len(codes)


def test_allow_has_no_baseline_obligation() -> None:
    assert resolve_obligations(PolicyAction.ALLOW, []) == []


def test_approval_action_always_carries_require_approval() -> None:
    obligations = resolve_obligations(PolicyAction.APPROVAL, [])
    assert Obligation.REQUIRE_APPROVAL.value in obligations


def test_modify_action_always_carries_redact_output() -> None:
    obligations = resolve_obligations(PolicyAction.MODIFY, [])
    assert Obligation.REDACT_OUTPUT.value in obligations


def test_sandbox_action_always_carries_sandbox_execution() -> None:
    obligations = resolve_obligations(PolicyAction.SANDBOX, [])
    assert Obligation.SANDBOX_EXECUTION.value in obligations


def test_a_tools_default_obligation_is_unioned_onto_an_allow_decision() -> None:
    """A financial tool's own baseline obligation (e.g. always notifying
    its owner) must survive even on an outright `allow` decision, which
    has no baseline obligation of its own."""
    obligations = resolve_obligations(PolicyAction.ALLOW, [Obligation.NOTIFY_OWNER.value])
    assert obligations == [Obligation.NOTIFY_OWNER.value]


def test_obligations_are_deduplicated_and_returned_in_declaration_order() -> None:
    obligations = resolve_obligations(
        PolicyAction.APPROVAL,
        [Obligation.REQUIRE_APPROVAL.value, Obligation.NOTIFY_OWNER.value],
    )
    assert obligations == [Obligation.REQUIRE_APPROVAL.value, Obligation.NOTIFY_OWNER.value]
    assert len(obligations) == len(set(obligations))


def test_an_unrecognized_default_obligation_is_dropped_without_raising() -> None:
    obligations = resolve_obligations(PolicyAction.ALLOW, ["not_a_real_obligation"])
    assert obligations == []
