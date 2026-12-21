"""Synchronous proxy orchestration (AG-T027).

Ties together the pieces from earlier tasks into the request flow ADR-0002
describes for the gateway's synchronous path: run pre-hooks against the
validated envelope/payload; if not blocked, call the (fixture, AG-T027)
upstream model; run post-hooks against its output; return one combined
decision. Kept separate from `app/main.py`'s endpoint (mirroring
`backend/app/services/*` - ADR-0001's thin-router convention applied to the
gateway too) so this orchestration is unit-testable without an ASGI app.

Only a `"prompt"` event actually represents a model call - the other event
types (`context`, `tool_call`, `tool_result`, `output`) still run through
pre/post hooks (nothing here should ever skip security observation), but
have no upstream completion to fetch, so `upstream_output` stays `None`.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from app.domain.hooks import Decision, HookResult, combine_decisions, run_post_hooks, run_pre_hooks
from app.domain.upstream import UpstreamModelClient
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import PromptPayload


@dataclass(frozen=True)
class ProxyResult:
    correlation_id: str
    session_id: str
    action_id: str
    organization_id: str
    event_type: str
    decision: Decision
    upstream_output: str | None
    pre_hook_results: tuple[HookResult, ...]
    post_hook_results: tuple[HookResult, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "correlation_id": self.correlation_id,
            "session_id": self.session_id,
            "action_id": self.action_id,
            "organization_id": self.organization_id,
            "event_type": self.event_type,
            "decision": self.decision,
            "upstream_output": self.upstream_output,
            "pre_hook_results": [r.reason for r in self.pre_hook_results],
            "post_hook_results": [r.reason for r in self.post_hook_results],
        }


async def handle_proxy_request(
    envelope: GatewayEnvelope,
    payload: BaseModel,
    *,
    upstream: UpstreamModelClient,
) -> ProxyResult:
    pre_results = run_pre_hooks(envelope, payload)
    pre_decision = combine_decisions(pre_results)

    upstream_output: str | None = None
    post_results: list[HookResult] = []

    if pre_decision != "BLOCK" and isinstance(payload, PromptPayload):
        upstream_output = await upstream.complete(payload.text)
        post_results = run_post_hooks(envelope, payload, upstream_output)

    final_decision = combine_decisions([*pre_results, *post_results])

    return ProxyResult(
        correlation_id=envelope.correlation_id,
        session_id=envelope.session_id,
        action_id=envelope.action_id,
        organization_id=str(envelope.organization_id),
        event_type=envelope.event_type,
        decision=final_decision,
        upstream_output=upstream_output,
        pre_hook_results=tuple(pre_results),
        post_hook_results=tuple(post_results),
    )


__all__ = ["ProxyResult", "handle_proxy_request"]
