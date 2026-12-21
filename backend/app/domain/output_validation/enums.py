"""Output/DLP/Action Validation vocabulary (AG-T066-T069; spec module 9,
ADR-0001)."""

from __future__ import annotations

from enum import StrEnum


class DestinationType(StrEnum):
    """Where a piece of AI output is about to go (AG-T068) - the axis
    `app.domain.output_validation.destination_policy` gates on. Distinct
    from `app.domain.tool_authorization.enums.TargetClass`, which
    classifies a *tool call's* target, not an *output's* destination."""

    USER_DISPLAY = "user_display"
    INTERNAL_SYSTEM = "internal_system"
    EXTERNAL_API = "external_api"
    FILE = "file"
    AI_TO_AI = "ai_to_ai"


class DestinationAction(StrEnum):
    """A destination-policy decision (AG-T068)."""

    ALLOW = "allow"
    REDACT = "redact"
    BLOCK = "block"


__all__ = ["DestinationAction", "DestinationType"]
