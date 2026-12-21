> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — User Guide

Audience: a viewer, analyst, approver or auditor using the AgentGuard web
application or API day to day.

## 1. Signing in

Open http://localhost:5173 and sign in with the local viewer account `soban` and password `soban123`. Keycloak verifies the credentials. Use the account menu to sign out. Deployments configured with an external issuer open its sign-in page instead.

Every API request can equally be made directly with `Authorization: Bearer
<token>`. The UI is a thin client over the API documented in
`openapi.backend.json`.

## 2. Finding your way around

The left navigation is grouped by what you are doing:

| Group | View | What it answers |
|---|---|---|
| Overview | **Dashboard** | What is my current AI risk posture? |
| Inventory | **AI asset registry** | What AI systems, models, agents, data sources and memory stores exist, and who owns them? |
| | **MCP & tool trust** | Which MCP servers and tools are registered, and what is each one's trust state? |
| Runtime | **Gateway decisions** | What has the gateway observed, right now? |
| | **Agent sessions** | Which sessions are live, what was delegated to them, and what can they actually do? |
| | **Prompt & RAG security** | Would this prompt and retrieved context be allowed, transformed or blocked? |
| | **Tool authorization** | Would this tool call be allowed, and why? |
| | **Memory & multi-agent** | What is in memory, was anything contaminated, and who talked to whom? |
| Oversight | **Approval inbox** | What needs a human decision? |
| | **Output & data-loss** | What sensitive content was caught before release? |
| | **Investigation** | What happened, in what order, and can I export it? |
| | **Audit trail** | Who did what, and who was refused? |
| Administration | **Policy administration** | Which policy version is live, and what would a change do? |
| | **Connectors** | What can each connector reach, is it healthy, and how do I revoke it? |

Only the views your role can use are shown. The API enforces the same rules
regardless — hiding a link is a courtesy, not the control.

Every view's filters live in the URL, so a filtered list can be bookmarked,
shared with a colleague, or reached with the browser's back button.

## 3. The dashboard

Each tile states the window it covers, links to the records it counted, and
separates current from historical values. A control category with no assurance
corpus is called out explicitly rather than shown as a reassuring zero — if the
overall coverage score is below 100%, the reason is on screen.

## 4. Reading a decision

Every decision carries machine reason codes (`risk:irreversible`,
`classification:external_destination`, `rag_acl:not_authorized`) and a
human-readable explanation built from them — never a bare "blocked". If a
decision looks wrong, the reason codes name exactly which rule fired.

## 5. Approving a high-risk request

1. Open **Approval inbox** and select a pending request. The change preview
   shows the requested tool, target, an argument digest (never the raw
   arguments), the risk summary and the required number of approvals.
2. Run a sandbox preview first. It is informational and never a live invocation
   — AgentGuard has no real tool-execution runtime (see
   `KNOWN_LIMITATIONS.md` §2) — but it shows exactly what the platform already
   knows about the request.
3. Approve or deny. A single denial resolves the request immediately, even under
   dual control. Approval requires as many distinct approvers as the request's
   own risk-driven policy demands: a destructive and irreversible action needs
   more than one.
4. A request that passes its expiry while still pending is swept to `expired`
   automatically the next time the queue is listed.

Every approval, denial and cancellation is written to the audit trail with the
approver's identity and the resulting status.

## 6. The audit trail

Visible to the Auditor and Admin roles. It records authentication, permission
changes, connector changes, policy changes, evidence access, exports, approvals,
state changes and administrative operations.

Two things worth knowing:

- **Denials are recorded as prominently as successes.** Filter `result=denied` to
  see everything that was refused — that is usually the more interesting half.
- **Records are append-only.** Nothing edits or deletes one; a correction is a
  new record referencing the original. Reading a piece of evidence (a gateway
  event's payload, for instance) is itself recorded as evidence access.

## 7. Accessibility

The application targets WCAG 2.2 AA and is audited automatically on every change:

- Full keyboard operation, with a visible focus indicator on every control and a
  *Skip to main content* link as the first tab stop.
- Status is never conveyed by colour alone — every badge carries its own text and
  a distinct shape.
- Light and dark themes, both contrast-audited. The toggle sits in the header and
  defaults to your operating system's preference.
- Responsive from phone to desktop: the navigation collapses to a drawer and
  tables stack into labelled cards rather than scrolling sideways.
