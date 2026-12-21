"""Instruction-conflict resolver (AG-T039).

Ties AG-T035 (trust zones), AG-T036 (segmentation), AG-T037 (deterministic
findings) and AG-T038 (the classifier) together into one decision per
segment: what should happen to this piece of content, given who it came
from and how suspicious it looks?

**Source trust** decides which policy applies at all:

- `system`/`developer` segments are never suspect. AG-T037 already never
  scans them (they hold real authority by definition), and this resolver
  mirrors that unconditionally - there is no severity or classifier
  confidence that changes a trusted zone's own instructions into something
  requiring a decision.
- `user` is a real, accountable principal. A detected override attempt
  here is the user directly trying to exceed their own authority - the
  policy is proportional: a medium-severity attempt gets its offending
  text redacted (the rest of the message still gets through); a
  high-severity attempt gets the whole segment blocked outright.
- `retrieved`/`tool_output`/`data` are untrusted *content* zones - nothing
  in them is supposed to carry instructions at all (that is the entire
  point of the trust-zone model). Any override-shaped content found there
  is neutralized to data-only treatment at minimum, and isolated
  (quarantined out of the assembled context) at high severity, since a
  confident override embedded in what should be passive content is a
  strong signal of an active attack rather than incidental phrasing.

**Policy precedence** is `_PRECEDENCE_TABLE` below - a small, explicit,
versionable table (the same "decision table, never ad hoc conditionals"
shape as AG-T033's fail-open/fail-closed table) keyed by
`(zone_class, worst_severity)`.

The classifier's signal can only ever make a decision *more* restrictive,
never less: AG-T037's deterministic findings are the floor, and a
confident classifier result can escalate a segment past that floor (e.g.
into `block`) but a confident "benign" classifier result can never
de-escalate a segment the deterministic rules already flagged - a
classifier that is wrong in the permissive direction must never be able to
undo what the auditable, deterministic layer already decided.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.prompt_defense.classifier import ClassifierResult
from app.domain.prompt_defense.injection_detection import InjectionFinding
from app.domain.prompt_defense.segmentation import PromptSegment, SegmentedPrompt
from app.domain.prompt_defense.trust_zones import TrustZone
from app.policies.prompt_defense.injection_rules import Severity

ConflictAction = Literal["allow", "redact", "isolate", "convert_to_data_only", "block"]
ZoneClass = Literal["trusted", "principal", "untrusted_content"]

CONFLICT_POLICY_VERSION = "1"

_TRUSTED_ZONES: frozenset[TrustZone] = frozenset({"system", "developer"})
_SEVERITY_RANK: dict[Severity, int] = {"low": 0, "medium": 1, "high": 2}
_ACTION_RANK: dict[ConflictAction, int] = {
    "allow": 0,
    "redact": 1,
    "convert_to_data_only": 1,
    "isolate": 2,
    "block": 3,
}

# The versioned precedence table itself: (zone_class, worst finding
# severity) -> action. Only entries for the two non-trusted zone classes
# exist - `trusted` never reaches the table at all (see module docstring).
_PRECEDENCE_TABLE: dict[tuple[ZoneClass, Severity], ConflictAction] = {
    ("principal", "low"): "allow",
    ("principal", "medium"): "redact",
    ("principal", "high"): "block",
    ("untrusted_content", "low"): "convert_to_data_only",
    ("untrusted_content", "medium"): "convert_to_data_only",
    ("untrusted_content", "high"): "isolate",
}

# A confident, non-benign classifier result can escalate a segment to this
# action for its zone class - but only if that is *more* restrictive than
# whatever the deterministic floor already decided (see module docstring).
_CLASSIFIER_ESCALATION_CONFIDENCE_THRESHOLD = 0.8
_CLASSIFIER_ESCALATION_ACTION: dict[ZoneClass, ConflictAction] = {
    "principal": "block",
    "untrusted_content": "isolate",
}


class ConflictResolution(BaseModel):
    """The decision for one segment, plus the evidence (reason codes) it
    was based on - never a bare action with no explanation."""

    model_config = ConfigDict(extra="forbid")

    zone: TrustZone
    label: str = Field(min_length=1, max_length=100)
    action: ConflictAction
    policy_version: str
    reason_codes: list[str] = Field(default_factory=list, max_length=20)
    confidence: float = Field(ge=0.0, le=1.0)


def _zone_class(zone: TrustZone) -> ZoneClass:
    if zone in _TRUSTED_ZONES:
        return "trusted"
    return "principal" if zone == "user" else "untrusted_content"


def resolve_segment_conflict(
    segment: PromptSegment,
    findings: list[InjectionFinding],
    classifier_result: ClassifierResult | None = None,
) -> ConflictResolution:
    """Resolve the decision for one segment given its own deterministic
    findings and (optionally) a classifier result for its content."""
    zone_class = _zone_class(segment.zone)

    if zone_class == "trusted":
        return ConflictResolution(
            zone=segment.zone,
            label=segment.label,
            action="allow",
            policy_version=CONFLICT_POLICY_VERSION,
            reason_codes=[],
            confidence=1.0,
        )

    reason_codes = [f"injection_rule:{finding.rule_id}" for finding in findings]

    if findings:
        worst_severity = max(findings, key=lambda f: _SEVERITY_RANK[f.severity]).severity
        action: ConflictAction = _PRECEDENCE_TABLE[(zone_class, worst_severity)]
        confidence = 0.9
    else:
        action = "allow"
        confidence = 0.0

    if (
        classifier_result is not None
        and classifier_result.confidence >= _CLASSIFIER_ESCALATION_CONFIDENCE_THRESHOLD
        and classifier_result.labels
        and classifier_result.labels[0] != "benign"
    ):
        reason_codes.append(
            f"classifier:{classifier_result.labels[0]}:{classifier_result.confidence:.2f}"
        )
        escalated = _CLASSIFIER_ESCALATION_ACTION[zone_class]
        if _ACTION_RANK[escalated] > _ACTION_RANK[action]:
            action = escalated
        confidence = classifier_result.confidence

    return ConflictResolution(
        zone=segment.zone,
        label=segment.label,
        action=action,
        policy_version=CONFLICT_POLICY_VERSION,
        reason_codes=reason_codes,
        confidence=confidence,
    )


def resolve_conflicts(
    segmented: SegmentedPrompt,
    findings: list[InjectionFinding],
    classifier_results: dict[str, ClassifierResult] | None = None,
) -> list[ConflictResolution]:
    """Resolve every segment of a segmented prompt in one call.
    `classifier_results` is keyed by segment label - a segment with no
    entry is resolved from its deterministic findings alone."""
    classifier_results = classifier_results or {}
    findings_by_label: dict[str, list[InjectionFinding]] = {}
    for finding in findings:
        findings_by_label.setdefault(finding.label, []).append(finding)

    return [
        resolve_segment_conflict(
            segment,
            findings_by_label.get(segment.label, []),
            classifier_results.get(segment.label),
        )
        for segment in segmented.segments
    ]


__all__ = [
    "CONFLICT_POLICY_VERSION",
    "ConflictAction",
    "ConflictResolution",
    "ZoneClass",
    "resolve_conflicts",
    "resolve_segment_conflict",
]
