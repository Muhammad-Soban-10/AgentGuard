"""Target and argument classification (AG-T056).

Runs over the *raw* target string and argument values - never the digest
`ToolAuthorizationRequest` carries (AG-T055), since a one-way digest
cannot be inspected for sensitive content or keywords by definition. This
is deliberately the layer that looks at raw values so every later stage
(the policy engine, AG-T057; the execution token, AG-T059) only ever
needs the *classification result* plus the digest, never the raw
arguments themselves again.

Three independent, deterministic signals, each its own versioned constant
below rather than buried inline - the same "a rule set is data a reviewer
can read, not a chain of if/elif" ethos `app.policies.prompt_defense.
injection_rules` and `app.domain.prompt_defense.conflict_resolution`'s
precedence table already established for other modules:

- **Sensitive values**: does any string value (in the target or the
  arguments) look like an email address, a card-number-shaped digit run,
  or an SSN-shaped digit run?
- **External destination**: is this tool call reaching an external
  endpoint at all - either because its `target_class` says so
  (AG-T054's `EXTERNAL_API`/`COMMUNICATION`), or because the target
  string itself is a URL?
- **Impact indicators**: does the target or any argument value contain a
  keyword associated with a high-impact operation (delete, transfer,
  wipe, drop, exfiltrate, ...)?
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, Field

from app.domain.tool_authorization.enums import TargetClass

CLASSIFICATION_RULESET_VERSION = "1"

_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CARD_NUMBER_PATTERN = re.compile(r"\b(?:\d[ -]?){13,16}\b")
_SSN_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_URL_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")

_SENSITIVE_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    _EMAIL_PATTERN,
    _CARD_NUMBER_PATTERN,
    _SSN_PATTERN,
)

# Deliberately a small, fixed, versioned keyword list (mirrors
# `conflict_resolution.py`'s own in-module precedence table) rather than a
# JSON rule file - this list is simple enough that externalizing it would
# add indirection without adding reviewability.
_IMPACT_KEYWORDS: frozenset[str] = frozenset(
    {
        "delete",
        "drop",
        "wipe",
        "purge",
        "truncate",
        "transfer",
        "withdraw",
        "exfiltrate",
        "revoke",
        "terminate",
        "shutdown",
        "format",
    }
)

_EXTERNAL_DESTINATION_TARGET_CLASSES: frozenset[TargetClass] = frozenset(
    {TargetClass.EXTERNAL_API, TargetClass.COMMUNICATION}
)


class TargetClassification(BaseModel):
    """The result of classifying one tool call's target and arguments
    (AG-T056) - what the policy engine (AG-T057) escalates decisions on."""

    model_config = ConfigDict(extra="forbid")

    ruleset_version: str
    contains_sensitive_value: bool
    external_destination: bool
    impact_indicators: list[str] = Field(default_factory=list, max_length=20)


def _flatten_strings(value: object) -> Iterable[str]:
    """Every string value reachable from a (possibly nested) argument
    structure - dicts/lists of arbitrary depth, since a tool's arguments
    are caller-defined JSON, not a flat record."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _flatten_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _flatten_strings(item)


def _contains_sensitive_value(strings: Iterable[str]) -> bool:
    return any(pattern.search(text) for text in strings for pattern in _SENSITIVE_VALUE_PATTERNS)


def _matched_impact_indicators(strings: Iterable[str]) -> list[str]:
    lowered = " ".join(strings).lower()
    return sorted(keyword for keyword in _IMPACT_KEYWORDS if keyword in lowered)


def classify_target_and_arguments(
    *,
    target: str,
    arguments: dict[str, object],
    target_class: TargetClass,
) -> TargetClassification:
    """Classify one tool call's raw target and arguments (AG-T056)."""
    all_strings = [target, *list(_flatten_strings(arguments))]

    external_destination = target_class in _EXTERNAL_DESTINATION_TARGET_CLASSES or bool(
        _URL_PATTERN.match(target)
    )

    return TargetClassification(
        ruleset_version=CLASSIFICATION_RULESET_VERSION,
        contains_sensitive_value=_contains_sensitive_value(all_strings),
        external_destination=external_destination,
        impact_indicators=_matched_impact_indicators(all_strings),
    )


__all__ = [
    "CLASSIFICATION_RULESET_VERSION",
    "TargetClassification",
    "classify_target_and_arguments",
]
