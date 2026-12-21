"""Safe assurance suite result modeling (AG-T077).

This module only models and aggregates results; it deliberately has no
knowledge of *how* a case is executed (that varies per category - some
call `prompt_rag_inspection_service.run_inspection`, some call
`scan_output_for_leaks`, some call `authorize_tool_action`, some call the
pure `is_memory_access_authorized`) - `investigation_service.
run_assurance_suite` owns running each category's fixtures and calling
`summarize_assurance_run` with the results, the same "pure aggregation
here, orchestration with I/O in services/" split the rest of this module
follows.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.domain.investigation.enums import FindingCategory


class AssuranceCheckOutcome(BaseModel):
    """One fixture case's pass/fail result against the real control it
    exercises."""

    model_config = ConfigDict(extra="forbid")

    category: FindingCategory
    case_id: str
    passed: bool
    detail: str


class AssuranceRunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cases: int
    passed_cases: int
    failed_cases: int
    outcomes: list[AssuranceCheckOutcome]
    corpus_versions: dict[str, str]


def summarize_assurance_run(
    outcomes: list[AssuranceCheckOutcome], *, corpus_versions: dict[str, str]
) -> AssuranceRunSummary:
    passed = sum(1 for outcome in outcomes if outcome.passed)
    return AssuranceRunSummary(
        total_cases=len(outcomes),
        passed_cases=passed,
        failed_cases=len(outcomes) - passed,
        outcomes=outcomes,
        corpus_versions=corpus_versions,
    )


__all__ = ["AssuranceCheckOutcome", "AssuranceRunSummary", "summarize_assurance_run"]
