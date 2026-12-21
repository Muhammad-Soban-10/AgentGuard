"""Pre/post security hook framework (AG-T027).

ADR-0003 (policy engine boundary) is future work: no real, versioned
security policy engine exists yet. What AG-T027 needs in the meantime is
the *shape* of the synchronous proxy path ADR-0002 describes - "call
backend domain services in-process for a policy decision on the synchronous
path" - wired up as real, callable pre/post hook chains, so a real policy
hook can be dropped in later (per ADR-0003) without changing the endpoint
that calls it. `_OBSERVE_ONLY_PLACEHOLDER_HOOK` is the same honest
placeholder decision the starter `/inspect` endpoint in `app/main.py`
already used ("no hard-coded final security decision logic") - it is not a
real policy hook, and every result it produces says so via `hook_name`.

`PRE_HOOKS`/`POST_HOOKS` are ordered lists rather than a single function so
a real implementation can register multiple independent hooks (a rate
limiter, a redaction check, a policy-engine call, ...) that each contribute
one decision; `combine_decisions` reduces them to the one decision the
caller acts on.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from app.schemas.envelope import GatewayEnvelope

Decision = Literal["ALLOW", "OBSERVE_ONLY", "BLOCK"]
HookFn = Callable[[GatewayEnvelope, BaseModel], "HookResult"]

# Ordered worst-to-best so `combine_decisions` can just take the "worst" of
# all contributing decisions via this ranking.
_DECISION_SEVERITY: dict[Decision, int] = {"BLOCK": 2, "OBSERVE_ONLY": 1, "ALLOW": 0}


@dataclass(frozen=True)
class HookResult:
    hook_name: str
    decision: Decision
    reason: str


def combine_decisions(results: Iterable[HookResult]) -> Decision:
    """The overall decision for a set of hook results: the single most
    restrictive decision any hook returned (BLOCK beats OBSERVE_ONLY beats
    ALLOW), or ALLOW if there are no results at all."""
    worst: Decision = "ALLOW"
    for result in results:
        if _DECISION_SEVERITY[result.decision] > _DECISION_SEVERITY[worst]:
            worst = result.decision
    return worst


def _observe_only_placeholder_hook(envelope: GatewayEnvelope, payload: BaseModel) -> HookResult:
    """Starter-only placeholder pending ADR-0003's real policy engine (see
    module docstring). Never blocks; every request it sees is only
    observed, never denied - callers must not mistake this for an actual
    security decision."""
    return HookResult(
        hook_name="observe_only_placeholder",
        decision="OBSERVE_ONLY",
        reason=(
            f"no versioned policy engine implemented yet (ADR-0003); "
            f"{envelope.event_type} event observed only"
        ),
    )


PRE_HOOKS: tuple[HookFn, ...] = (_observe_only_placeholder_hook,)
POST_HOOKS: tuple[HookFn, ...] = (_observe_only_placeholder_hook,)


def run_pre_hooks(envelope: GatewayEnvelope, payload: BaseModel) -> list[HookResult]:
    """Run every registered pre-hook against the validated envelope/payload,
    before any upstream model call is made."""
    return [hook(envelope, payload) for hook in PRE_HOOKS]


def run_post_hooks(
    envelope: GatewayEnvelope, payload: BaseModel, upstream_output: str
) -> list[HookResult]:
    """Run every registered post-hook against the upstream model's
    (fixture) output, after it has been produced but before it is returned
    to the caller."""
    del upstream_output  # unused by today's placeholder hook; a real
    # post-hook (AG-T028+) will inspect it.
    return [hook(envelope, payload) for hook in POST_HOOKS]


__all__ = [
    "POST_HOOKS",
    "PRE_HOOKS",
    "Decision",
    "HookResult",
    "combine_decisions",
    "run_post_hooks",
    "run_pre_hooks",
]
