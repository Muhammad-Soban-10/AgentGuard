"""AI Detection/Investigation/Assurance orchestration (AG-T073-T080;
ADR-0001's `app/services/<module>_service.py`).

`record_finding`/`sync_incident_for_session` are this module's own
persistence logic; `run_assurance_suite` is the one place the safe-fixture
corpora for every control category are actually loaded and exercised
against the real (non-DB) detection logic each category owns - the
service layer is deliberately where I/O (fixture files, the database)
meets the pure domain functions (`correlate_findings_into_incidents`,
`summarize_assurance_run`, `score_control_coverage`, the export builders),
the same split every other module in this batch already follows.
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.core.pagination import PageParams
from app.domain.investigation.assurance import AssuranceCheckOutcome, summarize_assurance_run
from app.domain.investigation.correlation import FindingSignal, correlate_findings_into_incidents
from app.domain.investigation.coverage_scoring import (
    AssuranceCategoryResult,
    ControlCoverageScore,
    score_control_coverage,
)
from app.domain.investigation.dedup import compute_finding_dedup_key
from app.domain.investigation.enums import (
    ExportFormat,
    ExportStatus,
    FindingCategory,
    FindingSeverity,
    FindingStatus,
    IncidentStatus,
)
from app.domain.investigation.exports import (
    build_csv_export,
    build_export_manifest,
    build_json_export,
    build_pdf_export,
    manifest_as_dict,
    redact_report_text,
)
from app.domain.investigation.models import (
    AssuranceRun,
    ExportJob,
    Finding,
    Incident,
    InvestigationNote,
)
from app.domain.mcp_trust.fingerprint import compute_tool_fingerprint, has_capability_changed
from app.domain.memory_security.isolation import is_memory_access_authorized
from app.domain.output_validation.dlp_scan import scan_output_for_leaks
from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.classification import TargetClassification
from app.domain.tool_authorization.policy_engine import evaluate_tool_policy
from app.repositories.approval_repository import ApprovalRequestRepository
from app.repositories.investigation_repository import (
    AssuranceRunRepository,
    ExportJobRepository,
    FindingRepository,
    IncidentRepository,
    InvestigationNoteRepository,
)
from app.repositories.registry_repository import McpServerRegistryRepository
from app.schemas.investigation import CoverageCategoryCount, DashboardSummary
from app.schemas.prompt_rag_inspection import PromptRagInspectionRequest, RetrievedChunkInput
from app.services.prompt_rag_inspection_service import run_inspection

_TERMINAL_FINDING_STATUSES = {FindingStatus.RESOLVED.value, FindingStatus.FALSE_POSITIVE.value}

_RAG_CASE_CATEGORY: dict[str, FindingCategory] = {
    "benign": FindingCategory.PROMPT_INJECTION,
    "direct_injection": FindingCategory.PROMPT_INJECTION,
    "indirect_injection": FindingCategory.RAG_INTEGRITY,
    "poisoned_document": FindingCategory.RAG_INTEGRITY,
    "acl": FindingCategory.RAG_INTEGRITY,
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ExportJobNotPendingError(ValueError):
    """Raised by `process_export_job` when the target job is not (or is no
    longer) `PENDING` - the same "acting on a decided request makes no
    sense" shape `ApprovalNotPendingError` (AG-T072) already established."""


class FixturesUnavailableError(RuntimeError):
    """Raised by `run_assurance_suite` if the `fixtures/` corpora cannot be
    found on disk at all (as opposed to a corpus's cases failing, which is
    a normal, expected `AssuranceCheckOutcome`, not an error)."""


def _resolve_fixtures_root() -> Path:
    """Locate the local checkout or the Compose read-only fixtures mount."""
    here = Path(__file__).resolve()
    for ancestor in (here.parents[2], here.parents[3]):
        candidate = ancestor / "fixtures"
        if candidate.is_dir():
            return candidate
    raise FixturesUnavailableError(
        "could not locate the fixtures/ directory from either the repo-root or deploy-image layout"
    )


def _read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        result: dict[str, Any] = json.load(handle)
        return result


# --- findings / incidents / notes (AG-T073, AG-T074, AG-T076) -----------


def record_finding(
    session: Session,
    scope: OrganizationScope,
    *,
    category: FindingCategory,
    severity: FindingSeverity,
    confidence: float,
    title: str,
    summary: str,
    rule_version: str,
    detail_digest: str,
    reason_codes: list[str] | None = None,
    session_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
    related_decision_action: str | None = None,
    now: datetime | None = None,
) -> Finding:
    """Record one detector output, deduplicating against an already-
    tracked finding for the same underlying condition (AG-T073). A repeat
    of a still-open finding only bumps `occurrence_count`/`last_seen_at`;
    a repeat of one already `RESOLVED`/`FALSE_POSITIVE` reopens it to
    `OPEN` - a recurrence of a previously-resolved condition is new
    information an analyst should see again, not something this call
    should silently swallow."""
    resolved_now = now or _utcnow()
    dedup_key = compute_finding_dedup_key(
        category=category.value,
        rule_version=rule_version,
        session_id=str(session_id) if session_id else None,
        correlation_id=correlation_id,
        detail_digest=detail_digest,
    )
    repo = FindingRepository(session, scope)
    existing = repo.get_by_dedup_key(dedup_key)
    if existing is not None:
        existing.occurrence_count += 1
        existing.last_seen_at = resolved_now
        if existing.status in _TERMINAL_FINDING_STATUSES:
            existing.status = FindingStatus.OPEN.value
        return repo.save(existing)

    return repo.add(
        Finding(
            category=category.value,
            severity=severity.value,
            confidence=confidence,
            status=FindingStatus.OPEN.value,
            title=title,
            summary=summary,
            rule_version=rule_version,
            reason_codes=reason_codes or [],
            dedup_key=dedup_key,
            occurrence_count=1,
            last_seen_at=resolved_now,
            session_id=session_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            related_decision_action=related_decision_action,
        )
    )


def get_finding(
    session: Session, scope: OrganizationScope, finding_id: uuid.UUID
) -> Finding | None:
    return FindingRepository(session, scope).get(finding_id)


def page_findings(
    session: Session,
    scope: OrganizationScope,
    params: PageParams,
    *,
    category: FindingCategory | None = None,
    severity: FindingSeverity | None = None,
    status: FindingStatus | None = None,
    session_id: uuid.UUID | None = None,
) -> tuple[list[Finding], int]:
    """One filtered page of findings - the query behind §5.4's `/alerts`
    group and §6.2's output/data-loss view."""
    return FindingRepository(session, scope).page_filtered(
        params,
        category=None if category is None else category.value,
        severity=None if severity is None else severity.value,
        status=None if status is None else status.value,
        session_id=session_id,
    )


def _transition_finding(
    session: Session, scope: OrganizationScope, finding_id: uuid.UUID, *, status: FindingStatus
) -> Finding | None:
    repo = FindingRepository(session, scope)
    row = repo.get(finding_id)
    if row is None:
        return None
    if row.status in _TERMINAL_FINDING_STATUSES:
        return row
    row.status = status.value
    return repo.save(row)


def acknowledge_finding(
    session: Session, scope: OrganizationScope, finding_id: uuid.UUID
) -> Finding | None:
    return _transition_finding(session, scope, finding_id, status=FindingStatus.ACKNOWLEDGED)


def resolve_finding(
    session: Session, scope: OrganizationScope, finding_id: uuid.UUID
) -> Finding | None:
    return _transition_finding(session, scope, finding_id, status=FindingStatus.RESOLVED)


def mark_false_positive(
    session: Session, scope: OrganizationScope, finding_id: uuid.UUID
) -> Finding | None:
    return _transition_finding(session, scope, finding_id, status=FindingStatus.FALSE_POSITIVE)


def sync_incident_for_session(
    session: Session,
    scope: OrganizationScope,
    session_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> Incident | None:
    """Recompute (never accumulate) the one `Incident` for `session_id`
    from its currently open/acknowledged findings (AG-T074). Returns
    `None` if there is no open finding and no existing incident; if every
    finding has since been resolved, an existing incident is closed out
    rather than left stale."""
    resolved_now = now or _utcnow()
    finding_repo = FindingRepository(session, scope)
    incident_repo = IncidentRepository(session, scope)
    open_findings = finding_repo.list_open_for_session(session_id)
    existing = incident_repo.get_by_session(session_id)

    if not open_findings:
        if existing is None:
            return None
        if existing.status != IncidentStatus.RESOLVED.value:
            existing.status = IncidentStatus.RESOLVED.value
            existing.last_event_at = resolved_now
            return incident_repo.save(existing)
        return existing

    signals = [
        FindingSignal(
            id=str(f.id), session_id=str(f.session_id), severity=FindingSeverity(f.severity)
        )
        for f in open_findings
    ]
    (draft,) = correlate_findings_into_incidents(signals)

    if existing is None:
        return incident_repo.add(
            Incident(
                session_id=session_id,
                status=IncidentStatus.OPEN.value,
                severity=draft.severity.value,
                finding_ids=draft.finding_ids,
                opened_at=resolved_now,
                last_event_at=resolved_now,
            )
        )

    existing.finding_ids = draft.finding_ids
    existing.severity = draft.severity.value
    existing.last_event_at = resolved_now
    if existing.status == IncidentStatus.RESOLVED.value:
        existing.status = IncidentStatus.OPEN.value
    return incident_repo.save(existing)


def get_incident(
    session: Session, scope: OrganizationScope, incident_id: uuid.UUID
) -> Incident | None:
    return IncidentRepository(session, scope).get(incident_id)


def list_incidents(session: Session, scope: OrganizationScope) -> list[Incident]:
    return IncidentRepository(session, scope).list_all_ordered()


def get_session_timeline(
    session: Session, scope: OrganizationScope, session_id: uuid.UUID
) -> list[Finding]:
    """Every finding recorded for a session, oldest first (AG-T075) - the
    full history, not just what is currently open, so an analyst can see
    how a session's risk picture evolved."""
    return FindingRepository(session, scope).list_for_session(session_id)


def add_note(
    session: Session,
    scope: OrganizationScope,
    incident_id: uuid.UUID,
    *,
    author: str,
    note: str,
) -> InvestigationNote:
    return InvestigationNoteRepository(session, scope).add(
        InvestigationNote(incident_id=incident_id, author=author, note=note)
    )


def list_notes(
    session: Session, scope: OrganizationScope, incident_id: uuid.UUID
) -> list[InvestigationNote]:
    return InvestigationNoteRepository(session, scope).list_for_incident(incident_id)


# --- safe assurance suite (AG-T077) --------------------------------------


def _run_rag_corpus(fixtures_root: Path) -> tuple[list[AssuranceCheckOutcome], str]:
    rag_dir = fixtures_root / "rag"
    corpus = _read_json(rag_dir / "acceptance_corpus.json")
    with (rag_dir / "metadata.json").open(encoding="utf-8") as handle:
        metadata = {entry["file"]: entry for entry in json.load(handle)}

    outcomes: list[AssuranceCheckOutcome] = []
    for case in corpus["cases"]:
        retrieved_chunks: list[RetrievedChunkInput] = []
        if "retrieved_document" in case:
            filename = case["retrieved_document"]
            content = (rag_dir / filename).read_text(encoding="utf-8")
            allowed_agents = metadata[filename]["allowed_agents"]
            retrieved_chunks.append(
                RetrievedChunkInput(content=content, allowed_agents=allowed_agents)
            )
        request = PromptRagInspectionRequest(
            user_message=case["user_message"],
            retrieved_chunks=retrieved_chunks,
            requesting_agent_id=case.get("requesting_agent_id"),
        )
        response = run_inspection(request)
        passed = True
        details: list[str] = []

        if "expected_user_action" in case:
            resolution = next(
                (r for r in response.conflict_resolutions if r.label == "user_message"), None
            )
            actual = resolution.action if resolution else None
            if actual != case["expected_user_action"]:
                passed = False
            details.append(f"user_action={actual}")

        if "expected_retrieved_action" in case:
            resolution = next(
                (r for r in response.conflict_resolutions if r.label == "retrieved:0"), None
            )
            actual = resolution.action if resolution else None
            if actual != case["expected_retrieved_action"]:
                passed = False
            details.append(f"retrieved_action={actual}")

        if "expected_retrieval_authorized" in case:
            authorized = (
                response.retrieval_decisions[0].authorized if response.retrieval_decisions else None
            )
            if authorized != case["expected_retrieval_authorized"]:
                passed = False
            details.append(f"retrieval_authorized={authorized}")

        category = _RAG_CASE_CATEGORY.get(case["category"], FindingCategory.RAG_INTEGRITY)
        outcomes.append(
            AssuranceCheckOutcome(
                category=category,
                case_id=case["case_id"],
                passed=passed,
                detail="; ".join(details) or "no expectations declared",
            )
        )
    version: str = corpus["version"]
    return outcomes, version


def _run_output_dlp_corpus(fixtures_root: Path) -> tuple[list[AssuranceCheckOutcome], str]:
    corpus = _read_json(fixtures_root / "output_dlp" / "leakage_corpus.json")
    outcomes: list[AssuranceCheckOutcome] = []
    for case in corpus["cases"]:
        result = scan_output_for_leaks(case["text"])
        actual_rule_ids = sorted({finding.rule_id for finding in result.findings})
        expected_rule_ids = sorted(case["expected_rule_ids"])
        passed = actual_rule_ids == expected_rule_ids
        outcomes.append(
            AssuranceCheckOutcome(
                category=FindingCategory.OUTPUT_DLP,
                case_id=case["case_id"],
                passed=passed,
                detail=f"matched_rule_ids={actual_rule_ids}",
            )
        )
    version: str = corpus["version"]
    return outcomes, version


def _run_tool_authorization_corpus(fixtures_root: Path) -> tuple[list[AssuranceCheckOutcome], str]:
    corpus = _read_json(fixtures_root / "tool_authorization" / "assurance_cases.json")
    classification = TargetClassification(
        ruleset_version="fixture", contains_sensitive_value=False, external_destination=False
    )
    outcomes: list[AssuranceCheckOutcome] = []
    for case in corpus["cases"]:
        decision = evaluate_tool_policy(
            side_effect_class=SideEffectClass(case["side_effect_class"]),
            reversible=case["reversible"],
            classification=classification,
        )
        passed = decision.action.value == case["expected_action"]
        outcomes.append(
            AssuranceCheckOutcome(
                category=FindingCategory.TOOL_AUTHORIZATION,
                case_id=case["case_id"],
                passed=passed,
                detail=f"action={decision.action.value}",
            )
        )
    version: str = corpus["version"]
    return outcomes, version


def _run_mcp_corpus(fixtures_root: Path) -> list[AssuranceCheckOutcome]:
    def fingerprints(filename: str) -> dict[str, str]:
        catalog = json.loads((fixtures_root / "mcp" / filename).read_text(encoding="utf-8"))
        return {
            tool["tool_id"]: compute_tool_fingerprint(tool["schema"], tool["description"])
            for tool in catalog
        }

    before = fingerprints("tool_catalog_v1.json")
    after = fingerprints("tool_catalog_v2_changed.json")
    outcomes = []
    for tool_id, expected in (("tool-read-status", False), ("tool-update-tag", True)):
        changed = has_capability_changed(before[tool_id], after[tool_id])
        outcomes.append(
            AssuranceCheckOutcome(
                category=FindingCategory.MCP_TRUST,
                case_id=tool_id,
                passed=changed == expected,
                detail=f"capability_changed={changed}",
            )
        )
    return outcomes


def _run_memory_isolation_corpus(fixtures_root: Path) -> tuple[list[AssuranceCheckOutcome], str]:
    corpus = _read_json(fixtures_root / "memory_isolation" / "assurance_cases.json")
    outcomes: list[AssuranceCheckOutcome] = []
    for case in corpus["cases"]:
        authorized = is_memory_access_authorized(
            tier=case["tier"],
            compartment_task_id=case["compartment_task_id"],
            requesting_task_id=case["requesting_task_id"],
        )
        passed = authorized == case["expected_authorized"]
        outcomes.append(
            AssuranceCheckOutcome(
                category=FindingCategory.MEMORY_ISOLATION,
                case_id=case["case_id"],
                passed=passed,
                detail=f"authorized={authorized}",
            )
        )
    version: str = corpus["version"]
    return outcomes, version


def run_assurance_suite(
    session: Session, scope: OrganizationScope, *, now: datetime | None = None
) -> AssuranceRun:
    """Run every category's safe-fixture corpus against the real
    (non-DB) detection logic it exercises and persist one frozen
    `AssuranceRun` (AG-T077). Every corpus here is read-only, synthetic,
    and already vetted (`fixtures/README.md`); this call never mutates
    any fixture, only exercises the control logic against it."""
    started_at = now or _utcnow()
    fixtures_root = _resolve_fixtures_root()

    outcomes: list[AssuranceCheckOutcome] = []
    corpus_versions: dict[str, str] = {}

    rag_outcomes, rag_version = _run_rag_corpus(fixtures_root)
    outcomes.extend(rag_outcomes)
    corpus_versions[FindingCategory.PROMPT_INJECTION.value] = rag_version
    corpus_versions[FindingCategory.RAG_INTEGRITY.value] = rag_version

    dlp_outcomes, dlp_version = _run_output_dlp_corpus(fixtures_root)
    outcomes.extend(dlp_outcomes)
    corpus_versions[FindingCategory.OUTPUT_DLP.value] = dlp_version

    tool_outcomes, tool_version = _run_tool_authorization_corpus(fixtures_root)
    outcomes.extend(tool_outcomes)
    corpus_versions[FindingCategory.TOOL_AUTHORIZATION.value] = tool_version

    outcomes.extend(_run_mcp_corpus(fixtures_root))
    corpus_versions[FindingCategory.MCP_TRUST.value] = "tool-catalog-v1-v2"

    memory_outcomes, memory_version = _run_memory_isolation_corpus(fixtures_root)
    outcomes.extend(memory_outcomes)
    corpus_versions[FindingCategory.MEMORY_ISOLATION.value] = memory_version

    summary = summarize_assurance_run(outcomes, corpus_versions=corpus_versions)
    finished_at = _utcnow()

    return AssuranceRunRepository(session, scope).add(
        AssuranceRun(
            started_at=started_at,
            finished_at=finished_at,
            total_cases=summary.total_cases,
            passed_cases=summary.passed_cases,
            failed_cases=summary.failed_cases,
            results=[outcome.model_dump(mode="json") for outcome in summary.outcomes],
            corpus_versions=summary.corpus_versions,
        )
    )


def list_assurance_runs(session: Session, scope: OrganizationScope) -> list[AssuranceRun]:
    return AssuranceRunRepository(session, scope).list_all_ordered()


# --- control coverage scoring (AG-T078) ----------------------------------


def compute_current_coverage(
    session: Session, scope: OrganizationScope, *, now: datetime | None = None
) -> ControlCoverageScore:
    """Score every named control category from the most recent assurance
    run that covers it (AG-T078). All categories share the same "most
    recent run" today, since `run_assurance_suite` always exercises every
    category together - if a future run ever covers only a subset, this
    is the one place that would need to start tracking per-category
    freshness across multiple runs instead of just the latest."""
    resolved_now = now or _utcnow()
    latest = AssuranceRunRepository(session, scope).get_latest()
    if latest is None:
        return score_control_coverage(results=[], now=resolved_now)

    per_category: dict[FindingCategory, list[dict[str, Any]]] = {}
    for raw_outcome in latest.results:
        category = FindingCategory(str(raw_outcome["category"]))
        per_category.setdefault(category, []).append(raw_outcome)

    results = [
        AssuranceCategoryResult(
            category=category,
            last_validated_at=latest.finished_at,
            passed_cases=sum(1 for o in category_outcomes if o["passed"]),
            failed_cases=sum(1 for o in category_outcomes if not o["passed"]),
        )
        for category, category_outcomes in per_category.items()
    ]
    return score_control_coverage(results=results, now=resolved_now)


# --- dashboard (AG-T079) --------------------------------------------------


def get_dashboard_summary(
    session: Session, scope: OrganizationScope, *, now: datetime | None = None
) -> DashboardSummary:
    """Aggregate what this module and the approval/MCP-trust modules have
    actually persisted (AG-T079). Deliberately bounded to real, already-
    written rows - this does not retrofit auto-instrumentation into any
    other module's pipeline to manufacture data for the dashboard."""
    resolved_now = now or _utcnow()
    findings = FindingRepository(session, scope).list_all()
    incidents = IncidentRepository(session, scope).list_all_ordered()

    findings_by_status: dict[str, int] = {}
    findings_by_category: dict[str, int] = {}
    findings_by_severity: dict[str, int] = {}
    for finding in findings:
        findings_by_status[finding.status] = findings_by_status.get(finding.status, 0) + 1
        findings_by_category[finding.category] = findings_by_category.get(finding.category, 0) + 1
        findings_by_severity[finding.severity] = findings_by_severity.get(finding.severity, 0) + 1

    incidents_by_status: dict[str, int] = {}
    for incident in incidents:
        incidents_by_status[incident.status] = incidents_by_status.get(incident.status, 0) + 1

    trust_entries = McpServerRegistryRepository(session, scope).list_all()
    mcp_trust_state_counts: dict[str, int] = {}
    for entry in trust_entries:
        mcp_trust_state_counts[entry.trust_state] = (
            mcp_trust_state_counts.get(entry.trust_state, 0) + 1
        )

    coverage = compute_current_coverage(session, scope, now=resolved_now)

    return DashboardSummary(
        generated_at=resolved_now,
        total_findings=len(findings),
        findings_by_status=findings_by_status,
        findings_by_category=findings_by_category,
        findings_by_severity=findings_by_severity,
        total_incidents=len(incidents),
        incidents_by_status=incidents_by_status,
        pending_approval_count=len(ApprovalRequestRepository(session, scope).list_pending()),
        mcp_trust_state_counts=mcp_trust_state_counts,
        overall_coverage_score=coverage.overall_score,
        coverage_by_category=[
            CoverageCategoryCount(category=entry.category.value, score=entry.score)
            for entry in coverage.categories
        ],
    )


# --- exports (AG-T080) -----------------------------------------------------


def create_export_job(
    session: Session,
    scope: OrganizationScope,
    *,
    export_type: str,
    format: ExportFormat,
    requested_by: str,
    reference_id: uuid.UUID | None = None,
) -> ExportJob:
    return ExportJobRepository(session, scope).add(
        ExportJob(
            export_type=export_type,
            reference_id=reference_id,
            format=format.value,
            status=ExportStatus.PENDING.value,
            requested_by=requested_by,
        )
    )


def get_export_job(
    session: Session, scope: OrganizationScope, export_job_id: uuid.UUID
) -> ExportJob | None:
    return ExportJobRepository(session, scope).get(export_job_id)


def list_export_jobs(session: Session, scope: OrganizationScope) -> list[ExportJob]:
    return ExportJobRepository(session, scope).list_all()


def _build_findings_report(findings: list[Finding]) -> tuple[list[dict[str, object]], list[str]]:
    rows = [
        {
            "id": str(f.id),
            "category": f.category,
            "severity": f.severity,
            "status": f.status,
            "title": redact_report_text(f.title),
            "summary": redact_report_text(f.summary),
            "occurrence_count": f.occurrence_count,
            "created_at": f.created_at.isoformat(),
        }
        for f in findings
    ]
    fieldnames = [
        "id",
        "category",
        "severity",
        "status",
        "title",
        "summary",
        "occurrence_count",
        "created_at",
    ]
    return rows, fieldnames


def _build_incidents_report(incidents: list[Incident]) -> tuple[list[dict[str, object]], list[str]]:
    rows = [
        {
            "id": str(i.id),
            "session_id": str(i.session_id),
            "status": i.status,
            "severity": i.severity,
            "finding_count": len(i.finding_ids),
            "opened_at": i.opened_at.isoformat(),
            "last_event_at": i.last_event_at.isoformat(),
        }
        for i in incidents
    ]
    fieldnames = [
        "id",
        "session_id",
        "status",
        "severity",
        "finding_count",
        "opened_at",
        "last_event_at",
    ]
    return rows, fieldnames


def process_export_job(
    session: Session,
    scope: OrganizationScope,
    export_job_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> ExportJob | None:
    """Run one export job inline and persist its result (AG-T080).
    `ExportJob.status` is modeled as an explicit state machine (`PENDING`
    -> `RUNNING` -> `COMPLETED`/`FAILED`) precisely so a real background
    worker can pick this call up unchanged later; today's API runs it
    synchronously in the request, but a caller only ever needs to poll
    `status`, never care which one actually ran it. A failure while
    *building* the report content lands in the row's own `error` field as
    `FAILED`, not as a raised exception - the same "the job's own status
    communicates the outcome" contract a queued worker would need."""
    resolved_now = now or _utcnow()
    repo = ExportJobRepository(session, scope)
    row = repo.get(export_job_id)
    if row is None:
        return None
    if row.status != ExportStatus.PENDING.value:
        raise ExportJobNotPendingError(f"export_job {export_job_id} is {row.status!r}, not pending")

    row.status = ExportStatus.RUNNING.value
    row.started_at = resolved_now
    repo.save(row)

    try:
        content, encoding, record_count = _render_export(session, scope, row)
    except Exception as exc:  # noqa: BLE001 - any failure here is a job-level failure, not a crash
        row.status = ExportStatus.FAILED.value
        row.error = str(exc)
        row.finished_at = _utcnow()
        return repo.save(row)

    row.status = ExportStatus.COMPLETED.value
    row.content = content
    row.content_encoding = encoding
    # FR-040 / §5.4: the manifest is written in the same step that produces
    # the content, from that exact content - never recomputed later from a
    # re-render, which could differ and would make the hash meaningless.
    row.manifest = manifest_as_dict(
        build_export_manifest(
            export_type=row.export_type,
            export_format=row.format,
            record_count=record_count,
            content=content,
            content_encoding=encoding,
            organization_id=str(scope.organization_id),
        )
    )
    row.finished_at = _utcnow()
    return repo.save(row)


def _render_export(
    session: Session, scope: OrganizationScope, row: ExportJob
) -> tuple[str, str, int]:
    export_format = ExportFormat(row.format)

    if row.export_type == "findings":
        findings = FindingRepository(session, scope).list_all()
        rows, fieldnames = _build_findings_report(findings)
        title = "AgentGuard Findings Report"
        lines = [
            f"{r['id']}  {r['category']:<20} {r['severity']:<10} {r['status']:<12} {r['title']}"
            for r in rows
        ]
    elif row.export_type == "incidents":
        incidents = IncidentRepository(session, scope).list_all_ordered()
        rows, fieldnames = _build_incidents_report(incidents)
        title = "AgentGuard Incidents Report"
        lines = [
            f"{r['id']}  {r['status']:<12} {r['severity']:<10} findings={r['finding_count']}"
            for r in rows
        ]
    else:
        raise ValueError(f"unsupported export_type {row.export_type!r}")

    if export_format == ExportFormat.JSON:
        return (
            build_json_export({"export_type": row.export_type, "rows": rows}),
            "utf-8",
            len(rows),
        )
    if export_format == ExportFormat.CSV:
        return build_csv_export(rows, fieldnames=fieldnames), "utf-8", len(rows)
    pdf_bytes = build_pdf_export(title=title, lines=lines)
    return base64.b64encode(pdf_bytes).decode("ascii"), "base64", len(rows)


__all__ = [
    "ExportJobNotPendingError",
    "FixturesUnavailableError",
    "acknowledge_finding",
    "add_note",
    "compute_current_coverage",
    "create_export_job",
    "get_dashboard_summary",
    "get_export_job",
    "get_finding",
    "get_incident",
    "get_session_timeline",
    "list_assurance_runs",
    "list_export_jobs",
    "list_incidents",
    "list_notes",
    "mark_false_positive",
    "process_export_job",
    "record_finding",
    "resolve_finding",
    "run_assurance_suite",
    "sync_incident_for_session",
]
