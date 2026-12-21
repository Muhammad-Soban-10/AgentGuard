# ADR-0001: Domain and Package Boundaries

Status: Accepted

## Context

AgentGuard has eleven mandatory logical modules (spec §3): AI Asset/Agent Registry, Security
Gateway/Telemetry, Prompt/Instruction Defense, RAG Ingestion/Context Integrity, Agent
Identity/Delegation/Session Manager, MCP Trust/Tool Registry, Tool Authorization/Action Firewall,
Memory/Multi-Agent Security, Output/DLP/Action Validation, Approval/Sandbox/Human Oversight, and
AI Detection/Investigation/Assurance. The repository template (execution package §2.1, §2.2)
fixes the top-level folders and package-ownership rules; this ADR fixes how the eleven modules map
onto those folders so that, working solo, every later task lands in a predictable place.

## Decision

- Each of the eleven modules gets its own subpackage under `backend/app/domain/<module>/` for
  entities/value objects, with a matching `backend/app/services/<module>_service.py` for
  orchestration and `backend/app/repositories/<module>_repository.py` for persistence.
- Provider/SDK-specific code (model APIs, MCP clients, RAG loaders, identity providers, ticketing)
  lives only in `backend/app/connectors/<provider>/` and must return canonical domain models —
  connectors never leak SDK types into `domain/` or `services/`.
- `backend/app/policies/` holds versioned, testable policy bundles (injection rules, tool
  authorization rules, DLP rules) as data + pure functions — no policy content in `services/` or
  the frontend.
- `backend/app/security/` holds authorization/RBAC/token/OIDC glue only — it enforces decisions
  made in `policies/`, it does not make policy decisions itself.
- `backend/app/api/v1/<resource>.py` routers stay thin: validate request, call one service method,
  return a schema. No business logic, no direct repository/SQL access from routers.
- `gateway/` (a separate deployable per the mandatory stack) owns transport concerns only:
  authentication of gateway clients, streaming interception, correlation-ID assignment, request
  envelopes. It calls into `backend` domain services for policy decisions — it must not embed
  policy logic itself (execution package §4.2, "Mandatory engineering behavior").
- `workers/` hosts all async jobs (registry sync, RAG scanning, assurance runs, report
  generation); it imports `backend/app/domain` and `services` as a library rather than
  duplicating logic.

## Consequences

- A solo developer can build one module end-to-end (domain → repository → service → API → tests)
  without touching the others, which is the basis for the phase-by-phase plan in
  `PROJECT_PLAN.md`.
- The connector/domain separation means provider adapters (mock or real) can be swapped later
  without touching policy or authorization code — required by execution package §2.2.
- Slight duplication risk across the eleven modules' service/repository boilerplate; accepted and
  mitigated by a shared base module (see ADR-0003 for where that lives).

## Gateway / policy / event compatibility impact

None — this ADR establishes the baseline; it does not change the mandatory stack, gateway
boundary, or event envelope defined in the spec.

## Rollback

Package boundaries are a source-layout decision only; reversible by moving files, with no data or
API contract impact, as long as it happens before any module ships an external API contract.
