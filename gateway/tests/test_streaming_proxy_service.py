"""AG-T028 evidence: "Streaming fixture tests including cancellation."""

from __future__ import annotations

import uuid

import pytest

from app.domain import streaming_proxy_service
from app.domain.hooks import HookResult
from app.domain.streaming_proxy_service import StreamOutcome, stream_proxy_response
from app.domain.upstream import FixtureUpstreamModelClient
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import PromptPayload


def _envelope() -> GatewayEnvelope:
    return GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-stream-1",
        session_id="sess-stream-1",
        action_id="act-stream-1",
        event_type="prompt",
        payload={"text": "tell me a short story"},
    )


class _OutcomeCapture:
    def __init__(self) -> None:
        self.outcomes: list[StreamOutcome] = []

    def __call__(self, outcome: StreamOutcome) -> None:
        self.outcomes.append(outcome)


@pytest.mark.asyncio
async def test_a_fully_consumed_stream_completes_and_runs_final_validation() -> None:
    envelope = _envelope()
    payload = PromptPayload(text="tell me a short story")
    capture = _OutcomeCapture()

    chunks = [
        chunk
        async for chunk in stream_proxy_response(
            envelope,
            payload,
            upstream=FixtureUpstreamModelClient(),
            max_buffer_bytes=10_000,
            on_outcome=capture,
        )
    ]

    assert "".join(chunks) == "[fixture-upstream-response] tell me a short story"
    assert len(capture.outcomes) == 1
    outcome = capture.outcomes[0]
    assert outcome.status == "completed"
    assert outcome.assembled_output == "".join(chunks)
    assert len(outcome.pre_hook_results) == 1
    assert len(outcome.post_hook_results) == 1  # the "final validation pass"
    assert outcome.decision == "OBSERVE_ONLY"


@pytest.mark.asyncio
async def test_a_stream_over_the_buffer_bound_stops_early_with_no_final_validation() -> None:
    envelope = _envelope()
    payload = PromptPayload(text="tell me a very long story indeed")
    capture = _OutcomeCapture()

    chunks = [
        chunk
        async for chunk in stream_proxy_response(
            envelope,
            payload,
            upstream=FixtureUpstreamModelClient(chunk_size=8),
            max_buffer_bytes=10,  # small enough to trip after 1-2 chunks
            on_outcome=capture,
        )
    ]

    assert sum(len(c) for c in chunks) <= 10 + 8  # stopped at most one chunk past the bound
    assert len(capture.outcomes) == 1
    outcome = capture.outcomes[0]
    assert outcome.status == "buffer_exceeded"
    assert outcome.decision == "BLOCK"
    assert outcome.post_hook_results == ()  # never reached final validation


@pytest.mark.asyncio
async def test_cancelling_mid_stream_records_a_cancelled_outcome_with_no_final_validation() -> None:
    envelope = _envelope()
    payload = PromptPayload(text="tell me a short story")
    capture = _OutcomeCapture()

    generator = stream_proxy_response(
        envelope,
        payload,
        upstream=FixtureUpstreamModelClient(),
        max_buffer_bytes=10_000,
        on_outcome=capture,
    )

    first_chunk = await generator.__anext__()
    second_chunk = await generator.__anext__()
    assert first_chunk and second_chunk

    # Simulate the HTTP client disconnecting mid-stream: the ASGI server
    # closes the async generator rather than continuing to pull from it.
    await generator.aclose()

    assert len(capture.outcomes) == 1
    outcome = capture.outcomes[0]
    assert outcome.status == "cancelled"
    assert outcome.post_hook_results == ()
    # Only what was actually produced before cancellation is in the buffer -
    # the rest of the (never-fetched) upstream response is not fabricated.
    assert outcome.assembled_output == first_chunk + second_chunk


@pytest.mark.asyncio
async def test_a_pre_hook_block_decision_stops_the_stream_before_any_upstream_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _always_block(envelope: GatewayEnvelope, payload: object) -> list[HookResult]:
        return [HookResult(hook_name="fake_blocker", decision="BLOCK", reason="test block")]

    monkeypatch.setattr(streaming_proxy_service, "run_pre_hooks", _always_block)

    envelope = _envelope()
    payload = PromptPayload(text="tell me a short story")
    capture = _OutcomeCapture()

    chunks = [
        chunk
        async for chunk in stream_proxy_response(
            envelope,
            payload,
            upstream=FixtureUpstreamModelClient(),
            max_buffer_bytes=10_000,
            on_outcome=capture,
        )
    ]

    assert chunks == []
    assert len(capture.outcomes) == 1
    assert capture.outcomes[0].status == "blocked"
    assert capture.outcomes[0].decision == "BLOCK"
