"""Destination policy (AG-T068).

Combines AG-T067's DLP scan result with *where the output is going* to
decide allow/redact/block, differentiating five destination kinds. The
three destinations that leave the platform's own trust boundary entirely
or reach another AI system outright - `external_api`, `file` and
`ai_to_ai` - block outright on any finding rather than attempting a
redact-and-continue, since a redaction bug there fails open into an actual
leak; `user_display` and `internal_system` redact and continue, mirroring
how a human reviewer or an internal system log can tolerate a redacted
value where an external system or another autonomous agent cannot be
trusted to recognize one."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.output_validation.dlp_scan import DlpScanResult
from app.domain.output_validation.enums import DestinationAction, DestinationType

DESTINATION_POLICY_VERSION = "1"

_BLOCK_ON_ANY_FINDING = frozenset(
    {DestinationType.EXTERNAL_API, DestinationType.FILE, DestinationType.AI_TO_AI}
)


class DestinationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: DestinationType
    action: DestinationAction
    policy_version: str
    reason_codes: list[str] = Field(default_factory=list, max_length=50)


def evaluate_destination_policy(
    *, destination: DestinationType, dlp_result: DlpScanResult
) -> DestinationDecision:
    if not dlp_result.findings:
        return DestinationDecision(
            destination=destination,
            action=DestinationAction.ALLOW,
            policy_version=DESTINATION_POLICY_VERSION,
            reason_codes=[],
        )
    reason_codes = [f"dlp:{finding.rule_id}" for finding in dlp_result.findings]
    action = (
        DestinationAction.BLOCK
        if destination in _BLOCK_ON_ANY_FINDING
        else DestinationAction.REDACT
    )
    return DestinationDecision(
        destination=destination,
        action=action,
        policy_version=DESTINATION_POLICY_VERSION,
        reason_codes=reason_codes,
    )


__all__ = ["DESTINATION_POLICY_VERSION", "DestinationDecision", "evaluate_destination_policy"]
