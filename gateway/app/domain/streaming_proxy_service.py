"""Streaming response interception (AG-T028).

ADR-0002: "Streaming responses are intercepted chunk-by-chunk with a
bounded buffer; the gateway never blocks indefinitely waiting for a full
response before applying output validation - it applies incremental checks
and a final validation pass at stream end." `stream_proxy_response` is that:
it re-runs the same pre-hooks `proxy_service.handle_proxy_request` runs,
then yields each upstream chunk to the caller as it arrives while
accumulating it in a bounded buffer, and runs post-hooks - the "final
validation pass" - against the fully assembled output only once the stream
actually finishes normally.

Three ways a stream can end, each producing a `StreamOutcome` with a
different `status` (delivered via the `on_outcome` callback, since an async
generator's return value can't otherwise be observed by its caller):

- `"completed"` - every chunk was produced and consumed; post-hooks ran
  against the full assembled output.
- `"buffer_exceeded"` - the assembled output crossed `max_buffer_bytes`
  before the upstream finished; iteration stops immediately (no further
  chunks are requested from `upstream`, none are yielded) rather than ever
  holding more than the bound in memory, and the outcome is treated as
  `BLOCK`-decided - a partial, cut-off response is never treated as
  validated output.
- `"cancelled"` - the *caller* stopped consuming early (the gateway's own
  client disconnected mid-stream; FastAPI/Starlette signal this by closing
  the async generator, which raises `GeneratorExit` at the suspended
  `yield`). No post-hooks run - there is no complete output to validate -
  and no chunks already sent to the disconnected client are re-sent or
  retried; the `finally` block below is what guarantees an outcome is still
  recorded even though the `try` body's own success/blocked paths never got
  to run their own `on_outcome` call.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from typing import Literal

from app.domain.hooks import Decision, HookResult, combine_decisions, run_post_hooks, run_pre_hooks
from app.domain.upstream import UpstreamModelClient
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import PromptPayload

StreamStatus = Literal["completed", "cancelled", "buffer_exceeded", "blocked"]


@dataclass(frozen=True)
class StreamOutcome:
    correlation_id: str
    session_id: str
    action_id: str
    organization_id: str
    status: StreamStatus
    decision: Decision
    assembled_output: str
    pre_hook_results: tuple[HookResult, ...]
    post_hook_results: tuple[HookResult, ...]


def _build_outcome(
    envelope: GatewayEnvelope,
    *,
    status: StreamStatus,
    decision: Decision,
    assembled: bytearray,
    pre_results: list[HookResult],
    post_results: list[HookResult],
) -> StreamOutcome:
    return StreamOutcome(
        correlation_id=envelope.correlation_id,
        session_id=envelope.session_id,
        action_id=envelope.action_id,
        organization_id=str(envelope.organization_id),
        status=status,
        decision=decision,
        assembled_output=assembled.decode(errors="replace"),
        pre_hook_results=tuple(pre_results),
        post_hook_results=tuple(post_results),
    )


async def stream_proxy_response(
    envelope: GatewayEnvelope,
    payload: PromptPayload,
    *,
    upstream: UpstreamModelClient,
    max_buffer_bytes: int,
    on_outcome: Callable[[StreamOutcome], None] | None = None,
) -> AsyncGenerator[str, None]:
    pre_results = run_pre_hooks(envelope, payload)
    pre_decision = combine_decisions(pre_results)

    if pre_decision == "BLOCK":
        if on_outcome is not None:
            on_outcome(
                _build_outcome(
                    envelope,
                    status="blocked",
                    decision="BLOCK",
                    assembled=bytearray(),
                    pre_results=pre_results,
                    post_results=[],
                )
            )
        return

    assembled = bytearray()
    outcome: StreamOutcome | None = None
    try:
        async for chunk in upstream.stream(payload.text):
            assembled.extend(chunk.encode())
            if len(assembled) > max_buffer_bytes:
                outcome = _build_outcome(
                    envelope,
                    status="buffer_exceeded",
                    decision="BLOCK",
                    assembled=assembled,
                    pre_results=pre_results,
                    post_results=[],
                )
                return
            yield chunk

        post_results = run_post_hooks(envelope, payload, assembled.decode())
        outcome = _build_outcome(
            envelope,
            status="completed",
            decision=combine_decisions([*pre_results, *post_results]),
            assembled=assembled,
            pre_results=pre_results,
            post_results=post_results,
        )
    finally:
        if outcome is None:
            # Neither the buffer-exceeded early `return` nor the normal
            # completion path ran - the only way to reach here is the
            # caller having abandoned iteration (a disconnect) while a
            # `yield` was suspended.
            outcome = _build_outcome(
                envelope,
                status="cancelled",
                decision="OBSERVE_ONLY",
                assembled=assembled,
                pre_results=pre_results,
                post_results=[],
            )
        if on_outcome is not None:
            on_outcome(outcome)


__all__ = ["StreamOutcome", "StreamStatus", "stream_proxy_response"]
