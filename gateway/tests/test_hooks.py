"""AG-T027 evidence: pre/post hook framework unit coverage."""

from __future__ import annotations

import uuid

from app.domain.hooks import HookResult, combine_decisions, run_post_hooks, run_pre_hooks
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import PromptPayload


def _envelope(event_type: str = "prompt") -> GatewayEnvelope:
    return GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-1",
        session_id="sess-1",
        action_id="act-1",
        event_type=event_type,  # type: ignore[arg-type]
        payload={"text": "hi"} if event_type == "prompt" else {},
    )


def test_combine_decisions_with_no_results_is_allow() -> None:
    assert combine_decisions([]) == "ALLOW"


def test_combine_decisions_takes_the_most_restrictive_result() -> None:
    results = [
        HookResult(hook_name="a", decision="ALLOW", reason="ok"),
        HookResult(hook_name="b", decision="OBSERVE_ONLY", reason="observed"),
    ]
    assert combine_decisions(results) == "OBSERVE_ONLY"


def test_combine_decisions_block_beats_everything() -> None:
    results = [
        HookResult(hook_name="a", decision="OBSERVE_ONLY", reason="observed"),
        HookResult(hook_name="b", decision="BLOCK", reason="blocked"),
        HookResult(hook_name="c", decision="ALLOW", reason="ok"),
    ]
    assert combine_decisions(results) == "BLOCK"


def test_run_pre_hooks_returns_the_placeholder_observe_only_result() -> None:
    envelope = _envelope()
    payload = PromptPayload(text="hi")

    results = run_pre_hooks(envelope, payload)

    assert len(results) == 1
    assert results[0].decision == "OBSERVE_ONLY"
    assert results[0].hook_name == "observe_only_placeholder"


def test_run_post_hooks_returns_the_placeholder_observe_only_result() -> None:
    envelope = _envelope()
    payload = PromptPayload(text="hi")

    results = run_post_hooks(envelope, payload, "some upstream output")

    assert len(results) == 1
    assert results[0].decision == "OBSERVE_ONLY"


def test_placeholder_hook_never_blocks_regardless_of_event_type() -> None:
    for event_type in ("prompt", "context", "tool_call", "tool_result", "output"):
        envelope = _envelope(event_type)
        payload = PromptPayload(text="hi") if event_type == "prompt" else PromptPayload(text="x")
        results = run_pre_hooks(envelope, payload)
        assert combine_decisions(results) != "BLOCK"
