"""Prompt/RAG inspection orchestration (AG-T045; ADR-0001's
`app/services/<module>_service.py`).

The one place AG-T035-T044's separate stages are actually run together
in sequence, for the sole purpose of producing one investigator-facing
report. Every module before this one stays a single-purpose, independently
testable stage; this service's one piece of cross-stage wiring is
`_enforce_retrieval_authorization` below - AG-T085's golden RAG-ACL E2E
workflow caught that `retrieval_decisions` was being computed and
reported, but never actually connected to `assemble_safe_context`, so a
chunk this function itself judged unauthorized for the requesting agent
still flowed into the assembled context. The fix reuses the exact
exclusion mechanism injection resolution already established
(`ConflictResolution.action` in `transform._EXCLUDED_ACTIONS`) rather than
inventing a second, parallel content-filtering path - not new policy, just
the existing one applied to a signal this function already had in hand.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain.prompt_defense.conflict_resolution import (
    CONFLICT_POLICY_VERSION,
    ConflictResolution,
    resolve_conflicts,
)
from app.domain.prompt_defense.injection_detection import InjectionFinding, detect_injection
from app.domain.prompt_defense.segmentation import segment_prompt
from app.domain.prompt_defense.transform import apply_transforms, assemble_safe_context
from app.domain.rag_ingestion.retrieval_authorization import RetrievalDecision, authorize_retrieval
from app.domain.rag_ingestion.trust_scoring import ContextTrustScore, score_context_trust
from app.schemas.prompt_rag_inspection import (
    PromptRagInspectionRequest,
    PromptRagInspectionResponse,
)


def _enforce_retrieval_authorization(
    resolutions: list[ConflictResolution], retrieval_decisions: list[RetrievalDecision]
) -> list[ConflictResolution]:
    """Override the resolution for any retrieved-chunk segment whose
    retrieval was judged unauthorized to `action="block"` - the same
    action injection resolution already uses to exclude a segment from
    `assemble_safe_context`. An authorized (or never-evaluated, when no
    `requesting_agent_id` was given) chunk's own resolution is left
    exactly as `resolve_conflicts` produced it."""
    denied_labels = {
        decision.chunk_id for decision in retrieval_decisions if not decision.authorized
    }
    if not denied_labels:
        return resolutions

    enforced: list[ConflictResolution] = []
    for resolution in resolutions:
        if resolution.label in denied_labels and resolution.action != "block":
            enforced.append(
                resolution.model_copy(
                    update={
                        "action": "block",
                        "policy_version": CONFLICT_POLICY_VERSION,
                        "reason_codes": [*resolution.reason_codes, "rag_acl:not_authorized"],
                    }
                )
            )
        else:
            enforced.append(resolution)
    return enforced


def run_inspection(request: PromptRagInspectionRequest) -> PromptRagInspectionResponse:
    """Run the full AG-T035-T044 pipeline over one prompt assembly and
    return one consolidated report.

    No classifier result is passed to `resolve_conflicts` here - this
    endpoint has no real classifier wired up yet (AG-T038's `Protocol`
    has no concrete implementation), so every resolution is deterministic
    (AG-T037's rules only), exactly as `resolve_segment_conflict` already
    behaves when `classifier_result` is omitted. That is a real,
    documented limitation of this endpoint today, not a hidden one - the
    response's `conflict_resolutions` reflect only deterministic findings
    until a real classifier is plugged in.
    """
    now = datetime.now(UTC)

    segmented = segment_prompt(
        system_instructions=request.system_instructions,
        developer_instructions=request.developer_instructions,
        user_message=request.user_message,
        attachments=list(request.attachments),
        retrieved_context=[chunk.content for chunk in request.retrieved_chunks],
    )
    findings = detect_injection(segmented)
    resolutions = resolve_conflicts(segmented, findings)

    findings_by_label: dict[str, list[InjectionFinding]] = {}
    for finding in findings:
        findings_by_label.setdefault(finding.label, []).append(finding)

    retrieval_decisions: list[RetrievalDecision] = []
    trust_scores: dict[str, ContextTrustScore] = {}
    for index, chunk in enumerate(request.retrieved_chunks):
        label = f"retrieved:{index}"

        if request.requesting_agent_id is not None:
            authorized = authorize_retrieval(chunk.allowed_agents, request.requesting_agent_id)
            reason_code = (
                f"acl:authorized:{request.requesting_agent_id}"
                if authorized
                else f"acl:not_authorized:{request.requesting_agent_id}"
            )
            retrieval_decisions.append(
                RetrievalDecision(
                    chunk_id=label,
                    chunk_index=index,
                    authorized=authorized,
                    reason_code=reason_code,
                )
            )

        trust_scores[label] = score_context_trust(
            source_trust_state=chunk.source_trust_state,
            has_signature=chunk.has_signature,
            ingested_at=chunk.ingested_at or now,
            now=now,
            injection_findings=findings_by_label.get(label, []),
        )

    resolutions = _enforce_retrieval_authorization(resolutions, retrieval_decisions)
    transformed = apply_transforms(segmented, resolutions, findings)
    assembled_safe_context = assemble_safe_context(transformed)

    return PromptRagInspectionResponse(
        segments=transformed,
        findings=findings,
        conflict_resolutions=resolutions,
        retrieval_decisions=retrieval_decisions,
        trust_scores=trust_scores,
        assembled_safe_context=assembled_safe_context,
    )


__all__ = ["run_inspection"]
