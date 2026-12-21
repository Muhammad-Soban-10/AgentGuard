# ADR-0002: Gateway Topology

Status: Accepted

## Context

The spec (§7.1, deployment topology Figure 5) mandates a separate `gateway` component sitting
between AI traffic and the backend, distinct from the management `api` service, both stateless and
horizontally scalable, sharing PostgreSQL/Redis/object storage. The execution package (§1.3–1.4)
requires the gateway to intercept prompts, streaming responses, agent events, tool calls and MCP
messages through pre/post security hooks, and to publish normalized events through a transactional
outbox (AG-T032) rather than calling policy synchronously inline everywhere.

## Decision

- Two deployable FastAPI processes: `api/` (CRUD, registry, dashboards, admin — end-user facing,
  authenticated via OIDC end-user tokens) and `gateway/` (AI-traffic interception — authenticated
  via separate gateway-client credentials per AG-T024).
- Gateway request flow: authenticate client → assign correlation/session/action IDs → validate
  against the canonical gateway envelope (AG-T023) → call backend domain services in-process
  (same Python runtime, imported as a library) for policy decisions on the synchronous path →
  return decision/execution token → asynchronously persist the full event via the outbox pattern
  so a slow database write never blocks the AI request path.
- Streaming responses are intercepted chunk-by-chunk with a bounded buffer (AG-T028); the gateway
  never blocks indefinitely waiting for a full response before applying output validation — it
  applies incremental checks and a final validation pass at stream end.
- Fail-open/fail-closed behavior is an explicit, versioned decision table keyed by action class
  (read-only, low-risk, high-risk, destructive) per AG-T033 — never a single global flag.

## Consequences

- Running `gateway` in-process against backend domain services (rather than over HTTP) keeps
  latency low enough to hit the spec's <100ms cached / <500ms standard decision targets (§9.3),
  at the cost of the two processes needing to deploy from the same versioned codebase.
- The outbox table becomes the single source of truth for "did this event get durably recorded",
  which is what makes the AG-T034 restart-safety requirement checkable.

## Gateway / policy / event compatibility impact

This ADR defines the gateway/event architecture required by the spec; it introduces no deviation
from it.

## Rollback

If in-process coupling proves impractical, the gateway can call the backend over an internal HTTP
API instead — this is a deployment-detail change, not a contract change, since the gateway
envelope and event schemas (AG-T023) stay the same either way.
