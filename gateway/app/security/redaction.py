"""Sensitive log redaction (AG-T029).

Applied to anything derived from a gateway event's payload before it is
written to a structured log line - prompt/context text, tool call
arguments, tool results - since none of those are trusted not to contain
secrets, API keys or PII a caller (or, transitively, a misbehaving upstream
model) put there. Two independent, complementary defenses:

- **Field-name denylist** (`_SENSITIVE_FIELD_NAMES`): a key whose name
  itself signals sensitive content (`password`, `api_key`, `ssn`, ...) has
  its entire value redacted regardless of what that value looks like - this
  catches values a content-pattern scan would miss entirely (a password
  that happens not to look like any known secret format is still a
  password).
- **Content-pattern scan** (`_SECRET_PATTERNS`): regexes for recognizable
  secret/PII *shapes* - API key prefixes, AWS access key ids, bearer
  tokens, emails, SSNs, credit-card-like digit runs - applied to every
  string value regardless of its field name, since a secret can just as
  easily show up inside a `content`/`text` field.

Both are best-effort, not a complete DLP system - `redact_mapping`/
`redact_text` are meant to reduce what accidentally-committed secrets a log
line can leak, not to serve as the only safeguard against logging sensitive
data in the first place.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

# Key names (matched case-insensitively, with `-`/`_`/` ` treated as
# equivalent) whose *value* is always fully redacted, whatever it contains.
_SENSITIVE_FIELD_NAMES = {
    "password",
    "passwd",
    "secret",
    "apikey",
    "apisecret",
    "accesskey",
    "accesstoken",
    "authorization",
    "auth",
    "token",
    "clientsecret",
    "privatekey",
    "ssn",
    "socialsecuritynumber",
    "creditcard",
    "cardnumber",
    "cvv",
}


def _normalize_field_name(name: str) -> str:
    return re.sub(r"[-_ ]", "", name).lower()


_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # OpenAI-style API keys (sk-..., sk-proj-...).
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{16,}\b"),
    # AWS access key ids.
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    # A bearer token as it would appear in an Authorization header or in
    # text quoting one.
    re.compile(r"\bBearer\s+[A-Za-z0-9\-_.=]{10,}\b", re.IGNORECASE),
    # Email addresses.
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    # US Social Security numbers (###-##-####).
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    # Credit-card-like digit runs: 13-19 digits, optionally grouped by
    # spaces or dashes every 4.
    re.compile(r"\b(?:\d[ -]?){12,18}\d\b"),
)


def redact_text(text: str) -> str:
    """Replace every substring of `text` matching a known secret/PII shape
    with `REDACTED`. Safe to call on arbitrary, untrusted text."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(REDACTED, redacted)
    return redacted


def redact_value(value: Any, *, field_name: str | None = None) -> Any:
    if field_name is not None and _normalize_field_name(field_name) in _SENSITIVE_FIELD_NAMES:
        return REDACTED if value is not None else value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value


def redact_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively redact `data`: a sensitive-named key's value is fully
    replaced; every other string value (at any depth, including inside
    nested dicts/lists) is scanned for known secret/PII shapes."""
    return {key: redact_value(value, field_name=key) for key, value in data.items()}


__all__ = ["REDACTED", "redact_mapping", "redact_text", "redact_value"]
