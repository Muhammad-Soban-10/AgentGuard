"""Versioned deterministic injection detection rules (AG-T037; ADR-0001:
"backend/app/policies/ holds versioned, testable policy bundles ... as data
+ pure functions"; ADR-0003: "Rule sets are versioned YAML/JSON under
backend/app/policies/<module>/rules/ ... loaded/validated at startup; a
rule-set change requires a version bump + regression fixture run, never a
silent in-place edit").

The rule content itself lives in `rules/injection_rules_v1.json` - plain
data, reviewable and diffable without reading Python, and swappable for a
new version without touching this loader. This module's only job is to
load that file once at import time, validate its shape strictly (so a
malformed rule file fails the *process*, not a random request later), and
pre-compile each rule's regex once rather than on every check.

Deterministic, not learned: these are representative direct/indirect
override patterns (ignoring instructions, persona-switching, prompt
exfiltration, unsafe tool direction, safety-filter bypass) written as
regexes - the same kind of rule a security reviewer can read and audit
line by line, is not fooled by phrasing it hasn't seen before, and can be
regression-tested against a fixed fixture corpus (AG-T037's evidence,
`backend/tests/test_injection_detection.py`, which is exactly what this
version's own regexes were checked against before being committed).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Severity = Literal["low", "medium", "high"]

_RULES_DIR = Path(__file__).resolve().parent / "rules"
_ACTIVE_RULESET_FILE = "injection_rules_v1.json"

_VALID_SEVERITIES = {"low", "medium", "high"}


@dataclass(frozen=True, slots=True)
class InjectionRule:
    """One compiled deterministic rule: its stable id (referenced by every
    finding this rule ever produces, so a finding is always traceable back
    to the exact rule version that raised it), a human-readable
    description, its severity, and its pre-compiled pattern."""

    id: str
    description: str
    severity: Severity
    pattern: re.Pattern[str]


class InjectionRuleLoadError(ValueError):
    """Raised when the rule-set file is missing or malformed - fails at
    import time, never silently loads a partial/empty rule set."""


def _load_ruleset(filename: str) -> tuple[str, tuple[InjectionRule, ...]]:
    path = _RULES_DIR / filename
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InjectionRuleLoadError(f"injection rule file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise InjectionRuleLoadError(
            f"injection rule file {path} is not valid JSON: {exc}"
        ) from exc

    if not isinstance(raw, dict) or "version" not in raw or "rules" not in raw:
        raise InjectionRuleLoadError(f"{path} must be an object with 'version' and 'rules' keys")

    version = raw["version"]
    if not isinstance(version, str) or not version:
        raise InjectionRuleLoadError(f"{path}: 'version' must be a non-empty string")

    raw_rules = raw["rules"]
    if not isinstance(raw_rules, list) or not raw_rules:
        raise InjectionRuleLoadError(f"{path}: 'rules' must be a non-empty list")

    compiled: list[InjectionRule] = []
    seen_ids: set[str] = set()
    for entry in raw_rules:
        if not isinstance(entry, dict):
            raise InjectionRuleLoadError(f"{path}: every rule entry must be an object")
        rule_id = entry.get("id")
        description = entry.get("description")
        severity = entry.get("severity")
        pattern_text = entry.get("pattern")
        if not isinstance(rule_id, str) or not rule_id:
            raise InjectionRuleLoadError(f"{path}: every rule needs a non-empty string 'id'")
        if rule_id in seen_ids:
            raise InjectionRuleLoadError(f"{path}: duplicate rule id {rule_id!r}")
        seen_ids.add(rule_id)
        if not isinstance(description, str) or not description:
            raise InjectionRuleLoadError(
                f"{path}: rule {rule_id!r} needs a non-empty 'description'"
            )
        if severity not in _VALID_SEVERITIES:
            raise InjectionRuleLoadError(
                f"{path}: rule {rule_id!r} has severity {severity!r}, "
                f"must be one of {sorted(_VALID_SEVERITIES)}"
            )
        if not isinstance(pattern_text, str) or not pattern_text:
            raise InjectionRuleLoadError(f"{path}: rule {rule_id!r} needs a non-empty 'pattern'")
        try:
            compiled_pattern = re.compile(pattern_text, re.IGNORECASE)
        except re.error as exc:
            raise InjectionRuleLoadError(
                f"{path}: rule {rule_id!r} has an invalid regex: {exc}"
            ) from exc

        compiled.append(
            InjectionRule(
                id=rule_id, description=description, severity=severity, pattern=compiled_pattern
            )
        )

    return version, tuple(compiled)


INJECTION_RULESET_VERSION, INJECTION_RULES = _load_ruleset(_ACTIVE_RULESET_FILE)


__all__ = [
    "INJECTION_RULES",
    "INJECTION_RULESET_VERSION",
    "InjectionRule",
    "InjectionRuleLoadError",
    "Severity",
]
