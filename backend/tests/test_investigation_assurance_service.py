"""AG-T077/T078 evidence (service layer): the safe assurance suite run
against the real, on-disk fixture corpora (not mocks) and control
coverage scoring computed from a persisted `AssuranceRun`.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.investigation.enums import FindingCategory
from app.services.investigation_service import compute_current_coverage, run_assurance_suite


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


# --- run_assurance_suite (AG-T077) ------------------------------------------


def test_running_the_suite_covers_every_control_category_at_least_once(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    run = run_assurance_suite(sqlite_session, scope)

    covered = {result["category"] for result in run.results}
    assert covered == {
        FindingCategory.PROMPT_INJECTION.value,
        FindingCategory.RAG_INTEGRITY.value,
        FindingCategory.OUTPUT_DLP.value,
        FindingCategory.TOOL_AUTHORIZATION.value,
        FindingCategory.MEMORY_ISOLATION.value,
        FindingCategory.MCP_TRUST.value,
    }


def test_running_the_suite_against_the_real_safe_fixtures_passes_every_case(
    sqlite_session: Session,
) -> None:
    """The fixture corpora encode their own expected outcomes - a real
    regression here would mean either the fixtures or the underlying
    control logic drifted."""
    scope = _scope()
    run = run_assurance_suite(sqlite_session, scope)

    failing = [r for r in run.results if not r["passed"]]
    assert failing == []
    assert run.total_cases == run.passed_cases
    assert run.failed_cases == 0
    assert run.total_cases >= 5 + 4 + 4 + 10  # rag + tool_auth + memory + dlp corpora


def test_the_persisted_run_records_every_corpus_version(sqlite_session: Session) -> None:
    scope = _scope()
    run = run_assurance_suite(sqlite_session, scope)
    assert set(run.corpus_versions) == {
        FindingCategory.PROMPT_INJECTION.value,
        FindingCategory.RAG_INTEGRITY.value,
        FindingCategory.OUTPUT_DLP.value,
        FindingCategory.TOOL_AUTHORIZATION.value,
        FindingCategory.MEMORY_ISOLATION.value,
        FindingCategory.MCP_TRUST.value,
    }
    assert all(version for version in run.corpus_versions.values())


def test_assurance_runs_are_organization_scoped(sqlite_session: Session) -> None:
    scope_a = _scope()
    scope_b = _scope()
    run_assurance_suite(sqlite_session, scope_a)
    from app.services.investigation_service import list_assurance_runs

    assert len(list_assurance_runs(sqlite_session, scope_a)) == 1
    assert len(list_assurance_runs(sqlite_session, scope_b)) == 0


# --- compute_current_coverage (AG-T078) -------------------------------------


def test_coverage_with_no_assurance_run_yet_is_all_unconfigured(sqlite_session: Session) -> None:
    scope = _scope()
    coverage = compute_current_coverage(sqlite_session, scope)
    assert coverage.overall_score == 0.0
    assert all(not entry.configured for entry in coverage.categories)


def test_coverage_after_a_clean_run_scores_every_covered_category_at_one(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    run_assurance_suite(sqlite_session, scope)
    coverage = compute_current_coverage(sqlite_session, scope)

    covered_categories = {
        FindingCategory.PROMPT_INJECTION,
        FindingCategory.RAG_INTEGRITY,
        FindingCategory.OUTPUT_DLP,
        FindingCategory.TOOL_AUTHORIZATION,
        FindingCategory.MEMORY_ISOLATION,
        FindingCategory.MCP_TRUST,
    }
    by_category = {entry.category: entry for entry in coverage.categories}
    for category in covered_categories:
        assert by_category[category].score == 1.0
        assert by_category[category].configured

    assert coverage.overall_score == 1.0
