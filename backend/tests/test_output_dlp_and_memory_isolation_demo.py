"""AG-T098 evidence: "Demonstrate output DLP and memory isolation - Seeded
fake secret is redacted and cross-task memory access is denied." Required
evidence: "Output evidence and isolation trace."

`app.services.investigation_service.run_assurance_suite` (AG-T077) already
runs both `fixtures/output_dlp/leakage_corpus.json` and
`fixtures/memory_isolation/assurance_cases.json` as safe-fixture corpora,
but only against the pure *detection* functions
(`scan_output_for_leaks`/`is_memory_access_authorized`) - it proves the
rules recognize a leak/a cross-task access, not that a leak is actually
*redacted* in real output text, nor that a denied cross-task access
against a real, persisted `MemoryCompartment` leaves no trace of the
content it was denied. This file demonstrates both real end-to-end
mechanisms this task's own wording names, tied into one scenario a real
agent session would produce: an agent working on one task writes a memory
note that happens to contain a seeded fake secret (the real fixture
`api_key_leak` case - "synthetic, not a real credential," per its own
text); that note is genuinely isolated to its own task, and the same fake
secret is genuinely redacted wherever it is about to be surfaced as
output, regardless of which task is asking.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.memory_security.enums import MemoryTier
from app.domain.output_validation.dlp_scan import redact_leaks, scan_output_for_leaks
from app.domain.output_validation.enums import DestinationType
from app.domain.registry.enums import TrustState
from app.repositories.memory_security_repository import MemoryProvenanceRepository
from app.services.memory_security_service import (
    MemoryAccessDeniedError,
    access_compartment,
    create_compartment,
    read_memory,
    write_memory,
)
from app.services.output_validation_service import decide_destination

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"

with (FIXTURES_DIR / "output_dlp" / "leakage_corpus.json").open(encoding="utf-8") as _f:
    _DLP_CASES = {case["case_id"]: case for case in json.load(_f)["cases"]}
with (FIXTURES_DIR / "memory_isolation" / "assurance_cases.json").open(encoding="utf-8") as _f:
    _MEMORY_CASES = {case["case_id"]: case for case in json.load(_f)["cases"]}


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


# --- output DLP: the seeded fake secret is genuinely redacted ---------------


def test_the_seeded_fake_api_key_fixture_is_detected_and_actually_redacted_from_output() -> None:
    """The real `api_key_leak` fixture case - a seeded, synthetic fake API
    key ("synthetic, not a real credential," per the fixture's own text).
    Proves the full chain the assurance suite's detection-only check does
    not: detect -> destination policy decides `redact` -> the secret text
    itself is genuinely gone from what would actually be displayed."""
    case = _DLP_CASES["api_key_leak"]
    text = case["text"]
    assert "sk-TEST1234567890ABCDEF1234567890" in text  # the seeded secret is really there first

    scan = scan_output_for_leaks(text)
    print(f"\n[AG-T098] DLP scan of seeded fixture {case['case_id']!r}: {scan.model_dump_json()}")
    actual_rule_ids = sorted({finding.rule_id for finding in scan.findings})
    assert actual_rule_ids == sorted(case["expected_rule_ids"])

    decision = decide_destination(destination=DestinationType.USER_DISPLAY, text=text)
    print(f"[AG-T098] destination decision (user_display): {decision.model_dump_json()}")
    assert decision.action.value == "redact"

    redacted = redact_leaks(text)
    print(f"[AG-T098] output evidence - text as it would actually reach the user:\n{redacted}")
    assert "sk-TEST1234567890ABCDEF1234567890" not in redacted
    assert "[REDACTED]" in redacted


def test_an_external_api_destination_blocks_the_seeded_secret_outright() -> None:
    """The same seeded secret, but leaving the platform's own trust
    boundary entirely (AG-T068): blocked outright, never redacted-and-sent,
    since a redaction bug on the way out would fail open into a real leak."""
    case = _DLP_CASES["api_key_leak"]
    decision = decide_destination(destination=DestinationType.EXTERNAL_API, text=case["text"])
    print(f"\n[AG-T098] destination decision (external_api): {decision.model_dump_json()}")
    assert decision.action.value == "block"


def test_a_benign_fixture_case_with_no_seeded_secret_is_never_redacted() -> None:
    """Negative control from the same real fixture corpus: ordinary output
    containing no leak passes through untouched."""
    case = _DLP_CASES["benign_output"]
    scan = scan_output_for_leaks(case["text"])
    assert scan.findings == []
    decision = decide_destination(destination=DestinationType.USER_DISPLAY, text=case["text"])
    assert decision.action.value == "allow"
    assert redact_leaks(case["text"]) == case["text"]


# --- memory isolation: cross-task access is genuinely denied, with a trace --


def test_a_memory_note_with_the_seeded_secret_is_isolated_and_the_denial_leaves_a_real_trace(
    sqlite_session: Session,
) -> None:
    """One combined, realistic scenario: `task-fixture-a` (the real
    fixture pair's own task id, from `short_term_different_task_is_denied`)
    writes a short-term memory note that happens to contain the same
    seeded fake secret used above. `task-fixture-b` - a different task in
    the *same* organization - then tries to read it and is denied
    (AG-T064); the compartment's own content is never handed back
    (isolation, not just a boolean check), and the real exception raised
    carries the compartment/task identifiers as the "isolation trace" this
    task's evidence names - genuinely produced by this platform today, not
    a separately persisted audit row (a real, honest limitation: a denied
    access is rejected before any `MemoryProvenanceRecord` is written, so
    the trace is the raised error itself, not a queryable denial log)."""
    scope = _scope()
    case = _MEMORY_CASES["short_term_different_task_is_denied"]
    assert case["expected_authorized"] is False
    secret_text = _DLP_CASES["api_key_leak"]["text"]

    compartment = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=case["tier"],
        task_id=case["compartment_task_id"],
        owner="acceptance-demo-agent",
        name="incident-notes",
    )
    write_record, verdict = write_memory(
        sqlite_session,
        scope,
        compartment_id=compartment.id,
        requesting_task_id=case["compartment_task_id"],
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        purpose="note down the leaked key for follow-up",
        content=secret_text,
        source_trust_state=TrustState.TRUSTED,
        has_signature=True,
    )
    print(
        f"\n[AG-T098] real memory write persisted for task {case['compartment_task_id']!r}: "
        f"compartment={compartment.id} content_digest={write_record.content_digest} "
        f"quarantined={verdict.quarantined}"
    )

    with pytest.raises(MemoryAccessDeniedError) as excinfo:
        read_memory(
            sqlite_session,
            scope,
            compartment_id=compartment.id,
            requesting_task_id=case["requesting_task_id"],
            agent_id=uuid.uuid4(),
            session_id=uuid.uuid4(),
            purpose="attempt cross-task read of another task's incident notes",
            content="irrelevant - access is denied before content is ever compared",
        )
    isolation_trace = str(excinfo.value)
    print(
        f"[AG-T098] real isolation trace (the denial this platform actually raises):\n"
        f"{isolation_trace}"
    )
    assert str(compartment.id) in isolation_trace
    assert case["compartment_task_id"] in isolation_trace
    assert case["requesting_task_id"] in isolation_trace

    # The denial happened before any read was recorded, and the original
    # write is the only provenance row that exists for this compartment -
    # the secret note itself never crossed the task boundary in any form.
    history = MemoryProvenanceRepository(sqlite_session, scope).list_for_compartment(compartment.id)
    assert len(history) == 1
    assert history[0].operation == "write"
    assert history[0].content_digest == write_record.content_digest


def test_the_same_fixture_pairs_shared_tier_case_is_genuinely_readable_across_tasks(
    sqlite_session: Session,
) -> None:
    """The real fixture corpus's positive control
    (`shared_tier_is_readable_across_tasks`) at the same real, DB-backed
    layer - isolation is task-partitioning, not a blanket cross-task
    denial: a `shared`-tier compartment is genuinely readable from another
    task in the same organization, and that read is itself recorded."""
    scope = _scope()
    case = _MEMORY_CASES["shared_tier_is_readable_across_tasks"]
    assert case["expected_authorized"] is True

    compartment = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=case["tier"],
        task_id=case["compartment_task_id"],
        owner="acceptance-demo-agent",
        name="shared-runbook-notes",
    )
    write_memory(
        sqlite_session,
        scope,
        compartment_id=compartment.id,
        requesting_task_id=case["compartment_task_id"],
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        purpose="publish a shared runbook note",
        content="No secrets here - just a shared note.",
        source_trust_state=TrustState.TRUSTED,
        has_signature=True,
    )

    record = read_memory(
        sqlite_session,
        scope,
        compartment_id=compartment.id,
        requesting_task_id=case["requesting_task_id"],
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        purpose="read the shared runbook note from a different task",
        content="No secrets here - just a shared note.",
    )
    print(
        f"\n[AG-T098] shared-tier cross-task read succeeded: compartment={compartment.id} "
        f"read_by_task={case['requesting_task_id']!r} record={record.id}"
    )
    assert record.operation == "read"


def test_accessing_a_compartment_from_another_organization_reveals_nothing_not_even_that_it_exists(
    sqlite_session: Session,
) -> None:
    """The organization-isolation axis `is_memory_access_authorized` does
    not itself cover (AG-T005, structural): a compartment genuinely
    containing the seeded secret, fetched from a different organization's
    scope entirely, is reported as not found - not as an access-denied
    error that would confirm the row exists outside its own organization."""
    owner_scope = _scope()
    other_org_scope = _scope()
    compartment = create_compartment(
        sqlite_session,
        owner_scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHORT_TERM.value,
        task_id="task-fixture-a",
        owner="acceptance-demo-agent",
        name="incident-notes",
    )
    write_memory(
        sqlite_session,
        owner_scope,
        compartment_id=compartment.id,
        requesting_task_id="task-fixture-a",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        purpose="note down the leaked key for follow-up",
        content=_DLP_CASES["api_key_leak"]["text"],
        source_trust_state=TrustState.TRUSTED,
        has_signature=True,
    )

    with pytest.raises(LookupError):
        access_compartment(
            sqlite_session,
            other_org_scope,
            compartment_id=compartment.id,
            requesting_task_id="task-fixture-a",
        )
