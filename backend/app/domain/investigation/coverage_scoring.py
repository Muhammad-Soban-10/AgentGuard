"""Control coverage scoring (AG-T078).

Pure scoring over one snapshot per assurance category (AG-T077's
`AssuranceCategoryResult`, defined here rather than in `assurance.py` to
keep this module import-free of the orchestration layer). Three
independent deductions, each attaching its own reason code so a caller can
always explain *why* a category scored what it did - "Scoring reason
tests" is this task's own evidence wording:

- `coverage:not_configured` - the category has never been run at all.
- `coverage:stale` - it has been run, but not within `freshness_window` of
  `now`.
- `coverage:failing_cases` - it is fresh, but at least one case failed;
  the score is the pass ratio, not a flat penalty, so 9/10 passing scores
  higher than 1/10 passing.

A category with no deductions scores 1.0. The overall score is the mean
across every named category, never just the categories that happen to be
configured - an unconfigured category pulls the overall score down rather
than being silently excluded from it, the same "missing control counts
against you" posture a real compliance scoring system would take.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict

from app.domain.investigation.enums import FindingCategory

COVERAGE_SCORING_VERSION = "1"

DEFAULT_FRESHNESS_WINDOW = timedelta(hours=24)


def _ensure_utc(value: datetime) -> datetime:
    """Normalize to a timezone-aware UTC datetime - the same SQLite-
    round-trip guard `approval.dual_control._ensure_utc` (AG-T072) and
    `tool_authorization.token_validation._ensure_utc` (AG-T059) already
    established: SQLite does not preserve tzinfo across a
    `DateTime(timezone=True)` round-trip, so a naive value read back from
    it is always treated as already being UTC, never as an error."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class AssuranceCategoryResult(BaseModel):
    """One category's outcome from the most recent assurance run covering
    it (AG-T077) - the input `score_control_coverage` scores."""

    model_config = ConfigDict(extra="forbid")

    category: FindingCategory
    last_validated_at: datetime | None
    passed_cases: int
    failed_cases: int


class CategoryCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: FindingCategory
    configured: bool
    last_validated_at: datetime | None
    score: float
    reason_codes: list[str]


class ControlCoverageScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scoring_version: str
    overall_score: float
    categories: list[CategoryCoverage]


def score_control_coverage(
    *,
    results: list[AssuranceCategoryResult],
    now: datetime,
    freshness_window: timedelta = DEFAULT_FRESHNESS_WINDOW,
) -> ControlCoverageScore:
    by_category = {result.category: result for result in results}
    categories: list[CategoryCoverage] = []

    for category in FindingCategory:
        if category == FindingCategory.OTHER:
            continue  # not a control surface with its own assurance coverage
        result = by_category.get(category)
        categories.append(_score_one_category(category, result, now, freshness_window))

    overall = sum(entry.score for entry in categories) / len(categories) if categories else 0.0
    return ControlCoverageScore(
        scoring_version=COVERAGE_SCORING_VERSION,
        overall_score=overall,
        categories=categories,
    )


def _score_one_category(
    category: FindingCategory,
    result: AssuranceCategoryResult | None,
    now: datetime,
    freshness_window: timedelta,
) -> CategoryCoverage:
    if result is None:
        return CategoryCoverage(
            category=category,
            configured=False,
            last_validated_at=None,
            score=0.0,
            reason_codes=["coverage:not_configured"],
        )

    reason_codes: list[str] = []
    is_stale = (
        result.last_validated_at is None
        or (_ensure_utc(now) - _ensure_utc(result.last_validated_at)) > freshness_window
    )
    if is_stale:
        reason_codes.append("coverage:stale")

    total = result.passed_cases + result.failed_cases
    pass_ratio = (result.passed_cases / total) if total > 0 else 0.0
    if result.failed_cases > 0:
        reason_codes.append("coverage:failing_cases")

    score = pass_ratio
    if is_stale:
        # Staleness caps the score rather than zeroing it - a category that
        # passed cleanly a week ago is still meaningfully better-covered
        # than one that has never been validated at all.
        score = min(score, 0.5)

    return CategoryCoverage(
        category=category,
        configured=True,
        last_validated_at=result.last_validated_at,
        score=score,
        reason_codes=reason_codes,
    )


__all__ = [
    "COVERAGE_SCORING_VERSION",
    "DEFAULT_FRESHNESS_WINDOW",
    "AssuranceCategoryResult",
    "CategoryCoverage",
    "ControlCoverageScore",
    "score_control_coverage",
]
