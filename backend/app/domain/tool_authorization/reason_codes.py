"""Decision reason-code explainability (AG-T058, first half): turning
`PolicyDecision.reason_codes` (machine codes, AG-T057) into human-readable
sentences a reviewer can read without knowing the code vocabulary.

A versioned lookup table, not a chain of if/elif - each machine code
*prefix* maps to a template; codes carrying a variable suffix (e.g.
`classification:impact_indicator:delete`) fill it into the template. An
unrecognized code still produces a readable (if generic) sentence rather
than being silently dropped - explainability must degrade gracefully, not
fail closed into an empty explanation.
"""

from __future__ import annotations

_TEMPLATES: dict[str, str] = {
    "risk:side_effect": "the tool's side-effect class is '{value}'",
    "risk:irreversible": "the tool's effect is not reversible",
    "classification:sensitive_value": "the request appears to contain a sensitive value",
    "classification:impact_indicator": "the request contains the high-impact keyword '{value}'",
    "classification:external_destination": "the request reaches an external destination",
}


def _humanize_one(code: str) -> str:
    parts = code.split(":")
    for prefix_len in range(len(parts), 0, -1):
        prefix = ":".join(parts[:prefix_len])
        template = _TEMPLATES.get(prefix)
        if template is not None:
            value = ":".join(parts[prefix_len:])
            return template.format(value=value)
    return f"an unrecognized policy signal was present: '{code}'"


def humanize_reason_codes(reason_codes: list[str]) -> list[str]:
    """Turn every machine `reason_codes` entry into one human-readable
    sentence, in the same order (AG-T058)."""
    return [_humanize_one(code) for code in reason_codes]


__all__ = ["humanize_reason_codes"]
