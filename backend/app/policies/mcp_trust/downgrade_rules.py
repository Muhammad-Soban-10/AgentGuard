"""Versioned trust-downgrade-on-change policy (AG-T053; ADR-0001:
"backend/app/policies/ holds versioned, testable policy bundles ... as data
+ pure functions"; mirrors `app.policies.prompt_defense.injection_rules`'s
load-once-validate-strictly-at-import-time shape).

The policy itself - what an MCP server's trust state downgrades *to* when
an unexpected tool schema/description change is observed on it - lives in
`rules/trust_downgrade_rules_v1.json` as plain, reviewable data, not a
Python if/elif chain. A rule-set change is a version bump + a new JSON
file, never a silent in-place edit (ADR-0003's rule-versioning convention,
reused here for a different module's policy).
"""

from __future__ import annotations

import json
from pathlib import Path

from app.domain.registry.enums import TrustState

_RULES_DIR = Path(__file__).resolve().parent / "rules"
_ACTIVE_RULESET_FILE = "trust_downgrade_rules_v1.json"


class TrustDowngradePolicyLoadError(ValueError):
    """Raised when the downgrade policy file is missing, malformed, or
    does not cover every `TrustState` member - fails at import time,
    never silently falls back to "no downgrade" for a state nobody
    remembered to list."""


def _load_policy(filename: str) -> tuple[str, dict[TrustState, TrustState]]:
    path = _RULES_DIR / filename
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise TrustDowngradePolicyLoadError(f"downgrade policy file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise TrustDowngradePolicyLoadError(
            f"downgrade policy file {path} is not valid JSON: {exc}"
        ) from exc

    if not isinstance(raw, dict) or "version" not in raw or "downgrades" not in raw:
        raise TrustDowngradePolicyLoadError(
            f"{path} must be an object with 'version' and 'downgrades' keys"
        )

    version = raw["version"]
    if not isinstance(version, str) or not version:
        raise TrustDowngradePolicyLoadError(f"{path}: 'version' must be a non-empty string")

    entries = raw["downgrades"]
    if not isinstance(entries, list) or not entries:
        raise TrustDowngradePolicyLoadError(f"{path}: 'downgrades' must be a non-empty list")

    table: dict[TrustState, TrustState] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise TrustDowngradePolicyLoadError(f"{path}: every entry must be an object")
        from_raw, to_raw = entry.get("from"), entry.get("to")
        try:
            from_state, to_state = TrustState(str(from_raw)), TrustState(str(to_raw))
        except ValueError as exc:
            raise TrustDowngradePolicyLoadError(
                f"{path}: entry {entry!r} has an invalid 'from'/'to' trust state"
            ) from exc
        if from_state in table:
            raise TrustDowngradePolicyLoadError(f"{path}: duplicate 'from' state {from_raw!r}")
        table[from_state] = to_state

    missing = set(TrustState) - table.keys()
    if missing:
        raise TrustDowngradePolicyLoadError(
            f"{path}: missing a downgrade entry for: {sorted(m.value for m in missing)}"
        )

    return version, table


TRUST_DOWNGRADE_POLICY_VERSION, TRUST_DOWNGRADE_TABLE = _load_policy(_ACTIVE_RULESET_FILE)


def downgraded_trust_state(current: TrustState) -> TrustState:
    """The trust state `current` downgrades to per the active policy, when
    an unexpected tool capability change is observed on its MCP server."""
    return TRUST_DOWNGRADE_TABLE[current]


__all__ = [
    "TRUST_DOWNGRADE_POLICY_VERSION",
    "TRUST_DOWNGRADE_TABLE",
    "TrustDowngradePolicyLoadError",
    "downgraded_trust_state",
]
