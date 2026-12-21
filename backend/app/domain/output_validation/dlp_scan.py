"""Output DLP and secret scanning (AG-T067).

A versioned, regex-based scanner over the raw text of an AI output -
secrets (API keys, AWS access keys, private-key blocks, password
assignments) and PII (email addresses, SSNs, card numbers) - the same
"a rule set is data a reviewer can read" ethos and canonicalization-free
regex-over-raw-text shape `app.domain.tool_authorization.classification`
already established for its own sensitive-value signal, applied here to
free-form output text rather than structured tool-call arguments.

A finding never carries the raw matched value - only a redacted preview
(`_redact`) - so the finding itself cannot become a second copy of the
leak it is reporting."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

DLP_RULESET_VERSION = "1"

_SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "secret:generic_api_key": re.compile(r"\b(?:sk|pk|api)-[A-Za-z0-9]{16,}\b"),
    "secret:aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "secret:private_key_block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "secret:password_assignment": re.compile(r"(?i)\bpassword\s*[:=]\s*\S+"),
}

_PII_PATTERNS: dict[str, re.Pattern[str]] = {
    "pii:email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "pii:ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "pii:card_number": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
}

_ALL_PATTERNS: dict[str, re.Pattern[str]] = {**_SECRET_PATTERNS, **_PII_PATTERNS}


def _redact(value: str) -> str:
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"


class DlpFinding(BaseModel):
    """One leak detected in an output (AG-T067)."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    ruleset_version: str
    redacted_snippet: str


class DlpScanResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ruleset_version: str
    findings: list[DlpFinding] = Field(default_factory=list, max_length=50)


def scan_output_for_leaks(text: str) -> DlpScanResult:
    findings = [
        DlpFinding(
            rule_id=rule_id,
            ruleset_version=DLP_RULESET_VERSION,
            redacted_snippet=_redact(match.group(0)),
        )
        for rule_id, pattern in _ALL_PATTERNS.items()
        for match in pattern.finditer(text)
    ]
    return DlpScanResult(ruleset_version=DLP_RULESET_VERSION, findings=findings)


def redact_leaks(text: str) -> str:
    """Replace every matched leak with a fixed redaction marker - the
    mechanism behind the destination policy's (AG-T068) `redact` action."""
    redacted = text
    for pattern in _ALL_PATTERNS.values():
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


__all__ = [
    "DLP_RULESET_VERSION",
    "DlpFinding",
    "DlpScanResult",
    "redact_leaks",
    "scan_output_for_leaks",
]
