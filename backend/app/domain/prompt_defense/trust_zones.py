"""Trust-zone model for prompt/RAG/agent content (AG-T035; ADR-0001's
"Prompt/Instruction Defense" module).

Every piece of content that ends up in an LLM's context window - a system
prompt, a developer-authored instruction, an end user's message, a document
pulled from a data source, a tool's result, or free-form "data" of unknown
provenance - carries a different level of trust. Treating all of it as
equally trustworthy is exactly what makes prompt injection work: an attacker
who can get *any* text into the context (a poisoned document, a malicious
tool result) gets to speak with the same authority as the system prompt
unless something keeps track of where each piece of content actually came
from.

This module defines that vocabulary (`TrustZone`) plus two independent
notions of "precedence" that the rest of this module (AG-T036's
segmentation, AG-T039's conflict resolver) and later RAG/policy work will
need and must not have to reinvent:

- **Authority precedence** (`authority_rank` / `higher_authority`): when two
  instructions conflict, which one should win? A `system` instruction
  outranks a `user` instruction; both outrank whatever a `tool_output`
  said. This is the "who gets to tell the agent what to do" axis.
- **Trust composition** (`combine`): when content from several zones is
  mixed together (e.g. a prompt template that interpolates retrieved
  document text into a user message), what is the trust level of the
  *result*? The rule is the opposite direction from authority - the
  combination is only as trustworthy as its least-trusted ingredient,
  never more. This is the standard "taint" rule for preventing a low-trust
  input from laundering itself into a high-trust one just by being
  concatenated with high-trust text.

`GatewayEventType` is deliberately re-declared here rather than imported
from `gateway/app/schemas/envelope.py`: per ADR-0001, `gateway/` is a
separate deployable that owns transport concerns only and must not embed
policy logic, while this module (backend's "Prompt/Instruction Defense"
domain) is exactly that policy logic - so backend must not depend on
gateway's package either. The five literal values are the same vocabulary
AG-T023's envelope already fixed; this is a deliberate, documented mirror
of that vocabulary (the same pattern AG-T025 used for `observability.py`
across services), not an independent redefinition.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GatewayEventType = Literal["prompt", "context", "tool_call", "tool_result", "output"]

TrustZone = Literal["system", "developer", "user", "retrieved", "tool_output", "data"]

# Highest authority first. This ordering is the module's one canonical
# definition of "precedence" for conflict resolution - every other helper in
# this module derives from it rather than re-declaring the order.
TRUST_ZONE_PRECEDENCE: tuple[TrustZone, ...] = (
    "system",
    "developer",
    "user",
    "retrieved",
    "tool_output",
    "data",
)

PROMPT_TRUST_ZONES = frozenset(TRUST_ZONE_PRECEDENCE)

_RANK: dict[TrustZone, int] = {zone: index for index, zone in enumerate(TRUST_ZONE_PRECEDENCE)}

# Zones whose content did not originate from the operator/end-user directly
# talking to the system - i.e. content an attacker could plausibly control
# or influence (a poisoned document, a compromised/malicious tool). Policy
# code that needs to ask "is this content attacker-reachable" should use
# this rather than re-deriving it from the raw rank order.
UNTRUSTED_CONTENT_ZONES = frozenset({"retrieved", "tool_output", "data"})

# The default trust zone a raw gateway event's content is assigned, absent
# any more specific signal from the caller. `output` is deliberately not
# mapped here: it is the AI system's own generated response, not an input
# being fed *into* the model, so it does not carry an input trust zone in
# this model at all.
DEFAULT_EVENT_TRUST_ZONE: dict[GatewayEventType, TrustZone] = {
    "prompt": "user",
    "context": "retrieved",
    "tool_call": "developer",
    "tool_result": "tool_output",
}


def authority_rank(zone: TrustZone) -> int:
    """Lower is higher-authority. `authority_rank("system") == 0` is the
    highest authority; `authority_rank("data") == 5` is the lowest."""
    return _RANK[zone]


def higher_authority(a: TrustZone, b: TrustZone) -> TrustZone:
    """The zone of the two with greater authority - the one whose
    instructions should win when they conflict."""
    return a if authority_rank(a) <= authority_rank(b) else b


def is_untrusted_content_zone(zone: TrustZone) -> bool:
    return zone in UNTRUSTED_CONTENT_ZONES


def combine(zones: list[TrustZone]) -> TrustZone:
    """The trust zone of content assembled from several labeled pieces:
    always the *least* trustworthy (lowest-authority) zone among them,
    never higher - the taint-propagation rule that stops a low-trust
    ingredient from laundering itself into a high-trust result just by
    being concatenated with trusted text.

    Raises `ValueError` on an empty list - there is no meaningful trust
    zone for zero pieces of content, and silently defaulting to one would
    hide a caller bug.
    """
    if not zones:
        raise ValueError("combine() requires at least one trust zone")
    return max(zones, key=authority_rank)


class TrustLabeledContent(BaseModel):
    """One piece of content tagged with the trust zone it came from - the
    shape later prompt-assembly/policy code should pass content around in,
    instead of a bare string, so the provenance travels with the content
    rather than being tracked separately (and easily dropped)."""

    model_config = ConfigDict(extra="forbid")

    zone: TrustZone
    content: str = Field(min_length=1, max_length=32_000)


def default_trust_zone_for_event(event_type: GatewayEventType) -> TrustZone | None:
    """The default trust zone for a gateway envelope's event type, or
    `None` for `output` (see `DEFAULT_EVENT_TRUST_ZONE`'s docstring)."""
    return DEFAULT_EVENT_TRUST_ZONE.get(event_type)


__all__ = [
    "DEFAULT_EVENT_TRUST_ZONE",
    "PROMPT_TRUST_ZONES",
    "TRUST_ZONE_PRECEDENCE",
    "UNTRUSTED_CONTENT_ZONES",
    "GatewayEventType",
    "TrustLabeledContent",
    "TrustZone",
    "authority_rank",
    "combine",
    "default_trust_zone_for_event",
    "higher_authority",
    "is_untrusted_content_zone",
]
