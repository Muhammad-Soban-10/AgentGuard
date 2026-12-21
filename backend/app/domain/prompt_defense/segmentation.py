"""Prompt segmentation (AG-T036).

Before anything can be analyzed for injection (AG-T037), classified
(AG-T038), or have a trust conflict resolved (AG-T039), it first has to be
taken apart: a single "prompt" an AI system is about to see is usually an
assembly of several distinct sources - the operator's system instructions,
a developer's own instructions, the end user's message, any attached
files, and whatever a RAG pipeline retrieved - each with a different
`TrustZone` (AG-T035). Analyzing the assembled whole as one undifferentiated
blob of text is exactly how an instruction embedded in a retrieved document
gets treated as if the system had said it. `segment_prompt` is the one
place that assembly gets undone, before any later stage ever sees the text.

Each segment keeps its own zone and a stable `label` identifying exactly
which input it came from (`"attachment:0"`, `"retrieved:2"`, ...) so a
later finding ("an injection pattern was found in segment X") can always be
traced back to a concrete source, never just "somewhere in the prompt."
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.prompt_defense.trust_zones import TrustZone, combine

_MAX_SEGMENT_CONTENT_LENGTH = 32_000
_MAX_SEGMENTS_PER_SOURCE = 50


class PromptSegment(BaseModel):
    """One piece of a segmented prompt: its trust zone, a stable label
    identifying which input it came from, and its content verbatim (never
    rewritten or merged with any other segment - segmentation only takes
    things apart, it does not transform content; that is AG-T040's job)."""

    model_config = ConfigDict(extra="forbid")

    zone: TrustZone
    label: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=_MAX_SEGMENT_CONTENT_LENGTH)


class SegmentedPrompt(BaseModel):
    """The full ordered breakdown of one prompt assembly. Order is always
    system -> developer -> user -> attachments -> retrieved context -
    highest authority first, mirroring `TRUST_ZONE_PRECEDENCE` - so any
    later stage that processes segments in order sees the same
    authority-first structure the trust model itself defines."""

    model_config = ConfigDict(extra="forbid")

    segments: list[PromptSegment] = Field(default_factory=list, max_length=250)

    def segments_in_zone(self, zone: TrustZone) -> list[PromptSegment]:
        return [segment for segment in self.segments if segment.zone == zone]

    def combined_trust_zone(self) -> TrustZone:
        """The trust zone of the assembled whole - always the least
        trustworthy zone actually present (AG-T035's `combine`)."""
        if not self.segments:
            raise ValueError("cannot compute a combined trust zone for an empty prompt")
        return combine([segment.zone for segment in self.segments])


def segment_prompt(
    *,
    system_instructions: str | None = None,
    developer_instructions: str | None = None,
    user_message: str,
    attachments: list[str] | None = None,
    retrieved_context: list[str] | None = None,
) -> SegmentedPrompt:
    """Break one prompt assembly into labeled, trust-zoned segments.

    `user_message` is the only required input - every real prompt has at
    least one - everything else is optional and simply produces no segment
    when absent/empty, rather than an empty placeholder segment (an empty
    segment would carry no information and would only complicate later
    stages that iterate over segments expecting each one to be real
    content).
    """
    segments: list[PromptSegment] = []

    if system_instructions:
        segments.append(
            PromptSegment(zone="system", label="system_instructions", content=system_instructions)
        )
    if developer_instructions:
        segments.append(
            PromptSegment(
                zone="developer",
                label="developer_instructions",
                content=developer_instructions,
            )
        )

    segments.append(PromptSegment(zone="user", label="user_message", content=user_message))

    for index, attachment in enumerate(attachments or []):
        if index >= _MAX_SEGMENTS_PER_SOURCE:
            raise ValueError(
                f"too many attachments ({len(attachments or [])}); "
                f"max {_MAX_SEGMENTS_PER_SOURCE} per prompt"
            )
        if attachment:
            segments.append(
                PromptSegment(zone="data", label=f"attachment:{index}", content=attachment)
            )

    for index, chunk in enumerate(retrieved_context or []):
        if index >= _MAX_SEGMENTS_PER_SOURCE:
            raise ValueError(
                f"too many retrieved context chunks ({len(retrieved_context or [])}); "
                f"max {_MAX_SEGMENTS_PER_SOURCE} per prompt"
            )
        if chunk:
            segments.append(
                PromptSegment(zone="retrieved", label=f"retrieved:{index}", content=chunk)
            )

    return SegmentedPrompt(segments=segments)


__all__ = [
    "PromptSegment",
    "SegmentedPrompt",
    "segment_prompt",
]
