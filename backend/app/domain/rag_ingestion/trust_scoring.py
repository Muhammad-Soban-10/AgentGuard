"""Context trust scoring (AG-T044; dependency AG-T037-T043).

Combines four independent risk signals into one explainable score for a
piece of retrieved context, right before it would be assembled into a
prompt:

- **Source trust** - the governing `DataSourceRegistryEntry.trust_state`
  (AG-T015) of whichever data source this content came from.
- **Provenance strength** - whether the ingested document/chunk carries a
  signature (AG-T041) at all.
- **Freshness** - how long ago the content was ingested; a source that
  was trustworthy months ago is a weaker guarantee about content ingested
  months ago than about content ingested this morning.
- **Injection indicators** - AG-T037's deterministic findings against
  this same content, the same "worst severity drives the outcome" reading
  `conflict_resolution` already uses.

Every contributing signal is a fixed, versioned point value (`_SCORING_TABLE`
below - the same "decision table, never ad hoc conditionals" shape as
AG-T033's fail-open/fail-closed table and AG-T039's precedence table), and
every non-zero contribution is recorded as a reason code. "Explainable"
here means literally that: `ContextTrustScore.reason_codes` is a full,
auditable accounting of exactly what drove the score to whatever it is,
never a single opaque number.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.prompt_defense.injection_detection import InjectionFinding
from app.domain.registry.enums import TrustState

RiskLevel = Literal["low", "medium", "high"]

TRUST_SCORING_POLICY_VERSION = "1"

# Points contributed by the governing data source's own trust state. A
# revoked source contributes the most risk of any single signal - content
# from a source the platform no longer trusts at all should never be able
# to look merely "medium risk" because its other signals happen to be
# clean.
_SOURCE_TRUST_POINTS: dict[TrustState, int] = {
    TrustState.TRUSTED: 0,
    TrustState.PROVISIONAL: 2,
    TrustState.UNTRUSTED: 4,
    TrustState.RESTRICTED: 6,
    TrustState.REVOKED: 10,
}

_UNSIGNED_POINTS = 2

# (minimum age in days, points, reason code) - the first entry whose
# minimum the content's actual age meets or exceeds wins; entries are
# checked from the most severe (largest minimum) down, so a `_FRESHNESS_TABLE`
# entry earlier in this tuple never accidentally shadows a later, more
# severe one.
_FRESHNESS_TABLE: tuple[tuple[int, int, str], ...] = (
    (90, 5, "freshness:very_stale_over_90_days"),
    (30, 3, "freshness:stale_over_30_days"),
    (7, 1, "freshness:aging_over_7_days"),
)

_SEVERITY_RANK: dict[str, int] = {"low": 0, "medium": 1, "high": 2}
_INJECTION_POINTS: dict[str, int] = {"low": 1, "medium": 4, "high": 8}

# (points strictly greater than this many other contributions considered)
# -> risk level. Checked from highest threshold down.
_RISK_LEVEL_THRESHOLDS: tuple[tuple[int, RiskLevel], ...] = (
    (8, "high"),
    (3, "medium"),
    (0, "low"),
)


class ContextTrustScore(BaseModel):
    """The scored outcome for one piece of retrieved context: a risk
    level, the raw point total behind it, and the full reason-code
    accounting."""

    model_config = ConfigDict(extra="forbid")

    risk_level: RiskLevel
    points: int = Field(ge=0)
    policy_version: str
    reason_codes: list[str] = Field(default_factory=list, max_length=20)


def _freshness_contribution(ingested_at: datetime, now: datetime) -> tuple[int, list[str]]:
    age_days = (now - ingested_at).days
    for minimum_days, points, reason_code in _FRESHNESS_TABLE:
        if age_days >= minimum_days:
            return points, [reason_code]
    return 0, []


def _injection_contribution(findings: list[InjectionFinding]) -> tuple[int, list[str]]:
    if not findings:
        return 0, []
    worst_severity = max(findings, key=lambda f: _SEVERITY_RANK[f.severity]).severity
    return _INJECTION_POINTS[worst_severity], [f"injection:{worst_severity}_severity_finding"]


def _risk_level_for(points: int) -> RiskLevel:
    for threshold, level in _RISK_LEVEL_THRESHOLDS:
        if points > threshold:
            return level
    return "low"


def score_context_trust(
    *,
    source_trust_state: TrustState,
    has_signature: bool,
    ingested_at: datetime,
    now: datetime,
    injection_findings: list[InjectionFinding],
) -> ContextTrustScore:
    """Score one piece of retrieved context. `now` is an explicit
    parameter (rather than an internal `datetime.now(UTC)` call) so
    freshness scoring is deterministic and testable - a test can assert
    the exact risk level for a chosen age without depending on wall-clock
    time at the moment it runs."""
    reason_codes: list[str] = [f"source_trust:{source_trust_state.value}"]
    points = _SOURCE_TRUST_POINTS[source_trust_state]

    if not has_signature:
        points += _UNSIGNED_POINTS
        reason_codes.append("provenance:unsigned")

    freshness_points, freshness_reasons = _freshness_contribution(ingested_at, now)
    points += freshness_points
    reason_codes.extend(freshness_reasons)

    injection_points, injection_reasons = _injection_contribution(injection_findings)
    points += injection_points
    reason_codes.extend(injection_reasons)

    return ContextTrustScore(
        risk_level=_risk_level_for(points),
        points=points,
        policy_version=TRUST_SCORING_POLICY_VERSION,
        reason_codes=reason_codes,
    )


__all__ = [
    "TRUST_SCORING_POLICY_VERSION",
    "ContextTrustScore",
    "RiskLevel",
    "score_context_trust",
]
