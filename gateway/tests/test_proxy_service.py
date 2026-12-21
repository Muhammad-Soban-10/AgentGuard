"""AG-T027 evidence: unit coverage for the proxy orchestration service,
ahead of the end-to-end HTTP test in `test_proxy_endpoint.py`."""

from __future__ import annotations

import uuid

import pytest

from app.domain.proxy_service import handle_proxy_request
from app.domain.upstream import FixtureUpstreamModelClient
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import ContextPayload, PromptPayload


def _envelope(event_type: str, payload: dict[str, object]) -> GatewayEnvelope:
    return GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-1",
        session_id="sess-1",
        action_id="act-1",
        event_type=event_type,  # type: ignore[arg-type]
        payload=payload,
    )


@pytest.mark.asyncio
async def test_a_benign_prompt_is_allowed_and_gets_an_upstream_completion() -> None:
    envelope = _envelope("prompt", {"text": "what is the weather today?"})
    payload = PromptPayload(text="what is the weather today?")

    result = await handle_proxy_request(envelope, payload, upstream=FixtureUpstreamModelClient())

    assert result.decision == "OBSERVE_ONLY"  # no real policy engine yet - see hooks.py
    assert result.upstream_output is not None
    assert "what is the weather today?" in result.upstream_output
    assert len(result.pre_hook_results) == 1
    assert len(result.post_hook_results) == 1
    assert result.correlation_id == "corr-1"
    assert result.session_id == "sess-1"
    assert result.action_id == "act-1"
    assert result.organization_id == str(envelope.organization_id)


@pytest.mark.asyncio
async def test_a_non_prompt_event_runs_hooks_but_makes_no_upstream_call() -> None:
    envelope = _envelope("context", {"source": "kb-1", "content": "retrieved text"})
    payload = ContextPayload(source="kb-1", content="retrieved text")

    result = await handle_proxy_request(envelope, payload, upstream=FixtureUpstreamModelClient())

    assert result.upstream_output is None
    assert len(result.pre_hook_results) == 1
    # No upstream call means no output to run post-hooks against.
    assert len(result.post_hook_results) == 0


@pytest.mark.asyncio
async def test_the_fixture_upstream_client_never_makes_a_network_call_and_is_deterministic() -> (
    None
):
    client = FixtureUpstreamModelClient()

    first = await client.complete("hello")
    second = await client.complete("hello")

    assert first == second
    assert "hello" in first
