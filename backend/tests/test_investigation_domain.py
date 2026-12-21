"""AG-T073/T074/T077/T078/T080 evidence: pure domain-layer unit tests for
`app.domain.investigation` - dedup key stability, event correlation,
assurance-run summarization, control-coverage scoring reason codes, and
the CSV/JSON/PDF export builders. No database involved; the DB-backed
orchestration (`record_finding`, `sync_incident_for_session`,
`run_assurance_suite`, `compute_current_coverage`, export jobs) is
covered separately in the service-level test files.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.domain.investigation.assurance import AssuranceCheckOutcome, summarize_assurance_run
from app.domain.investigation.correlation import FindingSignal, correlate_findings_into_incidents
from app.domain.investigation.coverage_scoring import (
    AssuranceCategoryResult,
    score_control_coverage,
)
from app.domain.investigation.dedup import compute_finding_dedup_key
from app.domain.investigation.enums import FindingCategory, FindingSeverity, max_severity
from app.domain.investigation.exports import (
    build_csv_export,
    build_json_export,
    build_pdf_export,
    redact_report_text,
)

# --- dedup (AG-T073) --------------------------------------------------------


def test_identical_inputs_produce_the_same_dedup_key() -> None:
    key_a = compute_finding_dedup_key(
        category="output_dlp",
        rule_version="1",
        session_id="session-1",
        correlation_id="corr-1",
        detail_digest="digest-1",
    )
    key_b = compute_finding_dedup_key(
        category="output_dlp",
        rule_version="1",
        session_id="session-1",
        correlation_id="corr-1",
        detail_digest="digest-1",
    )
    assert key_a == key_b


@pytest.mark.parametrize(
    "field",
    ["category", "rule_version", "session_id", "correlation_id", "detail_digest"],
)
def test_changing_any_field_changes_the_dedup_key(field: str) -> None:
    base = {
        "category": "output_dlp",
        "rule_version": "1",
        "session_id": "session-1",
        "correlation_id": "corr-1",
        "detail_digest": "digest-1",
    }
    changed = dict(base)
    changed[field] = "something-else"
    assert compute_finding_dedup_key(**base) != compute_finding_dedup_key(**changed)


def test_dedup_key_does_not_depend_on_severity_or_confidence_inputs() -> None:
    """`compute_finding_dedup_key` deliberately has no severity/confidence
    parameter at all - this test documents that omission rather than
    exercising a code path, guarding against a future signature change
    accidentally reintroducing severity-sensitivity."""
    import inspect

    signature = inspect.signature(compute_finding_dedup_key)
    assert "severity" not in signature.parameters
    assert "confidence" not in signature.parameters


# --- correlation (AG-T074) --------------------------------------------------


def test_findings_are_grouped_by_session_in_first_seen_order() -> None:
    signals = [
        FindingSignal(id="f1", session_id="session-b", severity=FindingSeverity.LOW),
        FindingSignal(id="f2", session_id="session-a", severity=FindingSeverity.HIGH),
        FindingSignal(id="f3", session_id="session-b", severity=FindingSeverity.MEDIUM),
    ]
    drafts = correlate_findings_into_incidents(signals)
    assert [d.session_id for d in drafts] == ["session-b", "session-a"]
    assert drafts[0].finding_ids == ["f1", "f3"]
    assert drafts[1].finding_ids == ["f2"]


def test_an_incidents_severity_is_its_worst_findings_severity() -> None:
    signals = [
        FindingSignal(id="f1", session_id="s1", severity=FindingSeverity.LOW),
        FindingSignal(id="f2", session_id="s1", severity=FindingSeverity.CRITICAL),
        FindingSignal(id="f3", session_id="s1", severity=FindingSeverity.MEDIUM),
    ]
    (draft,) = correlate_findings_into_incidents(signals)
    assert draft.severity == FindingSeverity.CRITICAL


def test_findings_with_no_session_id_are_excluded_not_grouped_under_a_sentinel() -> None:
    signals = [
        FindingSignal(id="f1", session_id=None, severity=FindingSeverity.HIGH),
        FindingSignal(id="f2", session_id="s1", severity=FindingSeverity.LOW),
    ]
    drafts = correlate_findings_into_incidents(signals)
    assert len(drafts) == 1
    assert drafts[0].finding_ids == ["f2"]


def test_max_severity_of_an_empty_list_is_low() -> None:
    assert max_severity([]) == FindingSeverity.LOW


# --- assurance summary (AG-T077) --------------------------------------------


def test_summarize_assurance_run_counts_pass_and_fail() -> None:
    outcomes = [
        AssuranceCheckOutcome(
            category=FindingCategory.OUTPUT_DLP, case_id="c1", passed=True, detail=""
        ),
        AssuranceCheckOutcome(
            category=FindingCategory.OUTPUT_DLP, case_id="c2", passed=False, detail=""
        ),
        AssuranceCheckOutcome(
            category=FindingCategory.TOOL_AUTHORIZATION, case_id="c3", passed=True, detail=""
        ),
    ]
    summary = summarize_assurance_run(outcomes, corpus_versions={"output_dlp": "1"})
    assert summary.total_cases == 3
    assert summary.passed_cases == 2
    assert summary.failed_cases == 1
    assert summary.outcomes == outcomes


# --- control coverage scoring reasons (AG-T078) -----------------------------


def test_an_unconfigured_category_scores_zero_with_not_configured_reason() -> None:
    now = datetime.now(UTC)
    score = score_control_coverage(results=[], now=now)
    by_category = {entry.category: entry for entry in score.categories}
    assert by_category[FindingCategory.OUTPUT_DLP].score == 0.0
    assert by_category[FindingCategory.OUTPUT_DLP].reason_codes == ["coverage:not_configured"]
    assert not by_category[FindingCategory.OUTPUT_DLP].configured


def test_a_fully_passing_fresh_category_scores_one_with_no_reason_codes() -> None:
    now = datetime.now(UTC)
    result = AssuranceCategoryResult(
        category=FindingCategory.OUTPUT_DLP,
        last_validated_at=now,
        passed_cases=10,
        failed_cases=0,
    )
    score = score_control_coverage(results=[result], now=now)
    entry = next(e for e in score.categories if e.category == FindingCategory.OUTPUT_DLP)
    assert entry.score == 1.0
    assert entry.reason_codes == []


def test_failing_cases_score_the_pass_ratio_not_a_flat_penalty() -> None:
    now = datetime.now(UTC)
    mostly_passing = AssuranceCategoryResult(
        category=FindingCategory.OUTPUT_DLP, last_validated_at=now, passed_cases=9, failed_cases=1
    )
    mostly_failing = AssuranceCategoryResult(
        category=FindingCategory.TOOL_AUTHORIZATION,
        last_validated_at=now,
        passed_cases=1,
        failed_cases=9,
    )
    score = score_control_coverage(results=[mostly_passing, mostly_failing], now=now)
    by_category = {entry.category: entry for entry in score.categories}
    assert by_category[FindingCategory.OUTPUT_DLP].score == pytest.approx(0.9)
    assert by_category[FindingCategory.OUTPUT_DLP].reason_codes == ["coverage:failing_cases"]
    assert by_category[FindingCategory.TOOL_AUTHORIZATION].score == pytest.approx(0.1)


def test_a_stale_category_is_capped_at_half_even_if_it_passed_cleanly() -> None:
    now = datetime.now(UTC)
    stale = AssuranceCategoryResult(
        category=FindingCategory.OUTPUT_DLP,
        last_validated_at=now - timedelta(days=7),
        passed_cases=10,
        failed_cases=0,
    )
    score = score_control_coverage(results=[stale], now=now, freshness_window=timedelta(hours=24))
    entry = next(e for e in score.categories if e.category == FindingCategory.OUTPUT_DLP)
    assert entry.score == 0.5
    assert entry.reason_codes == ["coverage:stale"]


def test_overall_score_is_the_mean_across_every_named_category_including_unconfigured() -> None:
    now = datetime.now(UTC)
    perfect = AssuranceCategoryResult(
        category=FindingCategory.OUTPUT_DLP, last_validated_at=now, passed_cases=1, failed_cases=0
    )
    score = score_control_coverage(results=[perfect], now=now)
    named_categories = [c for c in FindingCategory if c != FindingCategory.OTHER]
    assert len(score.categories) == len(named_categories)
    # every other category is unconfigured (score 0.0), one is perfect (1.0)
    expected = 1.0 / len(named_categories)
    assert score.overall_score == pytest.approx(expected)


# --- export builders (AG-T080) ----------------------------------------------


def test_json_export_round_trips_the_payload() -> None:
    payload = {"a": 1, "b": [1, 2, 3]}
    text = build_json_export(payload)
    assert json.loads(text) == payload


def test_csv_export_writes_a_header_and_one_row_per_input() -> None:
    text = build_csv_export(
        [{"id": "1", "title": "first"}, {"id": "2", "title": "second"}],
        fieldnames=["id", "title"],
    )
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows == [{"id": "1", "title": "first"}, {"id": "2", "title": "second"}]


def test_redact_report_text_removes_a_leaked_secret() -> None:
    redacted = redact_report_text("api key: sk-TEST1234567890ABCDEF1234567890")
    assert "sk-TEST1234567890ABCDEF1234567890" not in redacted
    assert "[REDACTED]" in redacted


def test_pdf_export_produces_bytes_starting_with_the_pdf_header() -> None:
    pdf_bytes = build_pdf_export(title="Report", lines=["line one", "line two"])
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert pdf_bytes.rstrip().endswith(b"%%EOF")


def test_pdf_export_paginates_long_reports_into_multiple_pages() -> None:
    many_lines = [f"line {i}" for i in range(200)]
    pdf_bytes = build_pdf_export(title="Long Report", lines=many_lines)
    # one "/Type /Page" object per page, distinct from "/Type /Pages"
    assert pdf_bytes.count(b"/Type /Page ") > 1


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler-utils not installed")
def test_pdf_export_is_a_real_pdf_a_real_reader_can_extract_text_from() -> None:
    pdf_bytes = build_pdf_export(
        title="Extraction Check", lines=["synthetic line alpha", "synthetic line beta"]
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_path = Path(tmpdir) / "report.pdf"
        pdf_path.write_bytes(pdf_bytes)
        result = subprocess.run(
            ["pdftotext", str(pdf_path), "-"], capture_output=True, text=True, check=True
        )
    assert "synthetic line alpha" in result.stdout
    assert "synthetic line beta" in result.stdout
    assert "Extraction Check" in result.stdout
