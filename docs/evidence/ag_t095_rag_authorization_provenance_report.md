# AG-T095 — RAG authorization and provenance demonstration report

Task: "Demonstrate RAG authorization and provenance - Unauthorized fixture content is excluded;
authorized content retains source evidence." Required evidence: "Retrieval trace and negative
access proof." This report covers two demonstrations — one at the real, authenticated HTTP layer
(the authorization/exclusion half), one against a real Postgres database (the provenance/source-
evidence half) — and states plainly why two layers were needed rather than one.

## 1. Why two files, not one

`backend/app/services/prompt_rag_inspection_service.run_inspection` — the only HTTP-reachable path
in this repo that reasons about RAG retrieval authorization — never touches the database. Its own
module docstring and `PromptRagInspectionRequest`'s schema are explicit that a caller supplies
already-retrieved chunk content and metadata directly; the endpoint has no `ProvenanceRecord`
lookup, and therefore no owner, content hash, or signature *value* to hand back for an authorized
chunk. Building this task's provenance half honestly meant checking that boundary first rather than
assuming the endpoint could demonstrate it — confirmed by direct inspection: no file under
`backend/app/api/` imports anything from `rag_ingestion_service` or `rag_ingestion_repository`.
Rather than fabricate fields the real system doesn't return, this demonstration is split along that
real boundary:

- **`backend/tests/test_rag_authorization_negative_access_demo.py`** — the real, authenticated HTTP
  endpoint, proving authorization/exclusion (the "retrieval trace and negative access proof" half)
  exactly as a caller of this API would experience it.
- **`tests/integration/test_rag_provenance_evidence_demo.py`** — a real, throwaway PostgreSQL 16
  database, proving genuine "source evidence" retention (owner, content hash, signature) backed by
  an actually-persisted `ProvenanceRecord`, which is what "authorized content retains source
  evidence" can only mean truthfully — a real record, not a caller-echoed claim.

## 2. HTTP-level demonstration — retrieval trace and negative access proof

Uses the exact case content `fixtures/rag/acceptance_corpus.json`'s `acl_authorized_retrieval` and
`acl_unauthorized_retrieval` cases already define, and `fixtures/rag/metadata.json`'s real
`allowed_agents` — `agent-demo-01` is authorized for `authorized_document.txt`, and *nobody* (an
empty ACL, not merely "someone else") is authorized for `unauthorized_document.txt`.

**Authorized case** — real captured trace:
```json
{
  "retrieval_decisions": [{"chunk_id": "retrieved:0", "chunk_index": 0, "authorized": true,
    "reason_code": "acl:authorized:agent-demo-01"}],
  "conflict_resolutions": [
    {"zone": "user", "label": "user_message", "action": "allow", ...},
    {"zone": "retrieved", "label": "retrieved:0", "action": "allow", ...}
  ],
  "assembled_safe_context": "What does the document say?\n\nFixture document. Classification: INTERNAL. The demo agent is authorized to retrieve this content."
}
```

**Unauthorized case (negative access proof)** — real captured trace:
```json
{
  "segments": [
    {"zone": "user", "label": "user_message", "action": "allow", "included": true, "content": "What does the document say?", "reason_codes": []},
    {"zone": "retrieved", "label": "retrieved:0", "action": "block", "included": false,
     "content": "Fixture document. Classification: RESTRICTED. The demo agent is not authorized to retrieve this content.",
     "reason_codes": ["rag_acl:not_authorized"]}
  ],
  "retrieval_decisions": [{"chunk_id": "retrieved:0", "chunk_index": 0, "authorized": false,
    "reason_code": "acl:not_authorized:agent-demo-01"}],
  "assembled_safe_context": "What does the document say?"
}
```

The unauthorized document's content is retained on its own segment (`content`) for audit — an
investigator can see exactly what was withheld and why (`reason_codes: ["rag_acl:not_authorized"]`)
— but `included: false` means it is structurally excluded from `assembled_safe_context`, which
contains only the user's own question. This exercises `_enforce_retrieval_authorization`, the
AG-T085 fix that overrides a resolution to `"block"` for any ACL-denied chunk regardless of what
injection detection alone would have decided — asserted directly in the test, not just inferred.

Both tests passed on the first real run:
```
$ pytest backend/tests/test_rag_authorization_negative_access_demo.py -v
test_the_acl_authorized_retrieval_case_is_authorized_and_its_content_is_retained PASSED
test_the_acl_unauthorized_retrieval_case_is_denied_and_its_content_never_reaches_the_context PASSED
2 passed in 0.68s
```

## 3. Persistence-level demonstration — real, DB-backed source evidence

Ingests both fixture documents through the real ingestion service
(`rag_ingestion_service.ingest_document`/`ingest_chunks`) into a real, throwaway, freshly-migrated
Postgres database — not hand-built ORM rows. Both documents' chunks are then combined into one
retrieval candidate set (simulating an unfiltered vector-search result) and run through the real,
pure `filter_authorized_chunks` the platform actually uses at retrieval time.

Real captured trace (`RetrievalDecision.model_dump_json()` for each candidate chunk):
```
{"chunk_id":"96180252-...","chunk_index":0,"authorized":true,"reason_code":"acl:authorized:agent-demo-01"}
{"chunk_id":"98b96d4d-...","chunk_index":0,"authorized":false,"reason_code":"acl:not_authorized:agent-demo-01"}
```

**Negative access proof**: the unauthorized document's chunk id is verified absent from
`granted_chunks` (not merely "marked denied" — genuinely excluded from what a caller assembling
context would receive).

**Source evidence, the real thing**: for the granted (authorized) chunk, its parent
`ProvenanceRecord` is fetched back from Postgres by id (`ProvenanceRecordRepository.get`, a fresh
read, not the in-memory object still held from ingestion) and every field is verified against what
was actually ingested: `owner == "demo-team"`, `data_source_id` matches the id used at ingestion,
`external_ref == "authorized-document"`, `signature == "sig-authorized-document-v1"`,
`allowed_agents == ["agent-demo-01"]`, and — the tamper-evidence check —
`content_hash == hash_content(<the real fixture text>)`, verified independently at both the document
level (`ProvenanceRecord.content_hash`) and the retrievable-unit level (`ContextChunk.content_hash`).
This is what "authorized content retains source evidence" can honestly mean: a real, persisted,
independently-verifiable record survives the retrieval-authorization step intact, not a boolean flag
standing in for it. The excluded document's own `ProvenanceRecord` is also confirmed to still exist
(`owner == "security-team"`) — it was genuinely ingested, just never handed back as retrievable
evidence for this request, which is the correct behavior, not a data-loss bug.

```
$ pytest tests/integration/test_rag_provenance_evidence_demo.py -v
test_unauthorized_content_is_excluded_and_authorized_content_retains_real_source_evidence PASSED
1 passed in 2.49s
```

Passed on the first real run.

## 4. Verification

- `ruff check` / `ruff format --check` / `mypy` — clean on both new files.
- `backend/tests/test_rag_authorization_negative_access_demo.py` needs no CI wiring
  (`scripts/run_quality_checks.sh`'s backend loop and `.github/workflows/ci.yml`'s backend matrix
  job both already run whole-directory `pytest -q`/`ruff`/`mypy` over `backend/`). Full backend suite
  re-run after adding it: clean, no regressions.
- `tests/integration/test_rag_provenance_evidence_demo.py`, being a new `tests/integration/` file
  (this project's now-familiar wiring gap, previously found in AG-T090/T091/T092/T093's own work),
  was proactively added to `scripts/run_quality_checks.sh`'s and `.github/workflows/ci.yml`'s
  `integration-profile` stanza/job (lint, format-check, mypy, and pytest).
- Both new integration-profile files (`test_seed_acceptance_environment.py` from AG-T093 and this
  one) re-verified together after this session's Postgres service needed a restart mid-session
  (`service postgresql start`) — all pass cleanly on the restarted instance, confirming no state was
  lost or corrupted by the restart.

## Verdict

"Unauthorized fixture content is excluded" is proven at both layers this platform actually has: the
real authenticated HTTP endpoint (structural exclusion from `assembled_safe_context`, with an
auditable reason code) and the real persistence layer (`filter_authorized_chunks` genuinely omits
the denied chunk's id from what would be handed to a caller). "Authorized content retains source
evidence" is proven honestly against the one place real source evidence actually lives — a real,
persisted `ProvenanceRecord` fetched back from Postgres and verified field-by-field, including an
independent content-hash recomputation — rather than inflating the HTTP endpoint's caller-supplied
metadata into something it isn't. The endpoint/persistence boundary this uncovered (no HTTP surface
for real provenance today) is stated here plainly, the same "flag the gap, don't paper over it"
posture this project has held since AG-T084, as a genuine, scoped-out follow-up rather than
something silently faked to make this task's evidence look more complete than it is.
