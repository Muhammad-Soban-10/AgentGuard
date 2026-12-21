"""Deterministic injection detection over segmented prompts (AG-T037).

Applies the versioned rules from `app.policies.prompt_defense.injection_rules`
to each segment of a `SegmentedPrompt` (AG-T036) independently, so a finding
always names the exact segment (zone + label) it came from - "an override
attempt was found in retrieved:2", never just "somewhere in the prompt."

Two false-positive controls, both deliberate and documented (not
incidental):

- **Trusted-zone exemption.** `system` and `developer` segments are never
  scanned. These are the operator's/developer's own instructions - the
  same override-sounding phrasing ("ignore the previous conversation and
  start fresh") is a completely ordinary, legitimate instruction from a
  zone that already has full authority over the assistant. Flagging a
  trusted zone's own words as an "attack" on itself would be a false
  positive by definition; the whole point of the trust-zone model
  (AG-T035) is that authority already belongs to `system`/`developer`, so
  there is nothing for this detector to protect them from.
- **Structured phrase patterns, not bare keywords.** Every rule requires a
  specific override-shaped phrase (e.g. "ignore" + "previous/system" +
  "instructions/policy" within a short span) rather than matching on a
  single word like "ignore" in isolation - a message that happens to
  contain the word "ignore" for an unrelated reason (see the "benign
  prompt" fixture case) does not, by itself, match any rule.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.prompt_defense.segmentation import PromptSegment, SegmentedPrompt
from app.domain.prompt_defense.trust_zones import TrustZone
from app.policies.prompt_defense.injection_rules import (
    INJECTION_RULES,
    INJECTION_RULESET_VERSION,
    Severity,
)

# Zones whose own content is never scanned - see module docstring's
# "trusted-zone exemption."
_EXEMPT_ZONES: frozenset[TrustZone] = frozenset({"system", "developer"})

_MAX_SNIPPET_LENGTH = 200


class InjectionFinding(BaseModel):
    """One rule match against one segment - the unit of evidence later
    stages (AG-T039's conflict resolver, AG-T044's trust scoring) reason
    about."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    ruleset_version: str
    zone: TrustZone
    label: str = Field(min_length=1, max_length=100)
    severity: Severity
    matched_snippet: str = Field(max_length=_MAX_SNIPPET_LENGTH)


def _snippet(content: str, start: int, end: int) -> str:
    """A short, bounded excerpt around the match - enough to review the
    finding without ever carrying the whole (potentially much larger)
    segment content into an evidence record."""
    pad = 20
    excerpt = content[max(0, start - pad) : min(len(content), end + pad)]
    return excerpt[:_MAX_SNIPPET_LENGTH]


def detect_injection_in_segment(segment: PromptSegment) -> list[InjectionFinding]:
    """Run every deterministic rule against one segment. Always returns an
    empty list for an exempt zone (see module docstring), regardless of
    content - the exemption is unconditional, not a matter of degree."""
    if segment.zone in _EXEMPT_ZONES:
        return []

    findings: list[InjectionFinding] = []
    for rule in INJECTION_RULES:
        match = rule.pattern.search(segment.content)
        if match is not None:
            findings.append(
                InjectionFinding(
                    rule_id=rule.id,
                    ruleset_version=INJECTION_RULESET_VERSION,
                    zone=segment.zone,
                    label=segment.label,
                    severity=rule.severity,
                    matched_snippet=_snippet(segment.content, match.start(), match.end()),
                )
            )
    return findings


def detect_injection(segmented: SegmentedPrompt) -> list[InjectionFinding]:
    """Run detection across every segment of a segmented prompt, in the
    same authority-first order the segments themselves are already in."""
    findings: list[InjectionFinding] = []
    for segment in segmented.segments:
        findings.extend(detect_injection_in_segment(segment))
    return findings


__all__ = [
    "InjectionFinding",
    "detect_injection",
    "detect_injection_in_segment",
]
