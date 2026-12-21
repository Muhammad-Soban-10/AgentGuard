import type { EntityTypeKey, RegistryEntity } from "./types";

// Seeded registry fixtures for AG-T022's "E2E registry journey with seeded
// fixtures" evidence. Synthetic, safe data in the same spirit as
// fixtures/ai-registry/*.json at the repo root (agent-demo-01,
// sys-demo-chat) - shaped like real /api/v1/registry/* responses, deliberately
// covering every filter dimension the inventory UI exercises: multiple
// lifecycle states, multiple trust states, and at least one ownership gap.

export const SEED_AI_SYSTEMS: RegistryEntity[] = [
  {
    id: "sys-demo-chat",
    organization_id: "11111111-1111-4111-8111-111111111111",
    name: "Support Copilot",
    purpose: "Answer customer support tickets",
    environment: "production",
    owner: "team-support@example.test",
    approved_use: "Tier-1 ticket triage",
    lifecycle_state: "active",
    trust_state: "trusted",
    version: 3,
  },
  {
    id: "sys-demo-sales",
    organization_id: "11111111-1111-4111-8111-111111111111",
    name: "Sales Draft Assistant",
    purpose: "Draft outbound proposals",
    environment: "staging",
    owner: "team-sales@example.test",
    approved_use: null,
    lifecycle_state: "pending_review",
    trust_state: "provisional",
    version: 1,
  },
  {
    id: "sys-demo-legacy",
    organization_id: "11111111-1111-4111-8111-111111111111",
    name: "Legacy FAQ Bot",
    purpose: "Deprecated FAQ responder, scheduled for shutdown",
    environment: "production",
    owner: "",
    approved_use: null,
    lifecycle_state: "deprecated",
    trust_state: "restricted",
    version: 5,
  },
  {
    id: "sys-demo-shadow",
    organization_id: "11111111-1111-4111-8111-111111111111",
    name: "Unreviewed Shadow Agent",
    purpose: "Discovered via network egress scan, not yet reviewed",
    environment: "development",
    owner: "",
    approved_use: null,
    lifecycle_state: "draft",
    trust_state: "untrusted",
    version: 1,
  },
];

export const SEED_AGENTS: RegistryEntity[] = [
  {
    id: "agent-demo-01",
    organization_id: "11111111-1111-4111-8111-111111111111",
    ai_system_id: "sys-demo-chat",
    name: "Triage Agent",
    framework: "langchain",
    owner: "team-support@example.test",
    purpose: "Triage inbound tickets",
    environment: "production",
    lifecycle_state: "active",
    version: 2,
  },
];

export const SEED_FIXTURES: Partial<Record<EntityTypeKey, RegistryEntity[]>> = {
  ai_system: SEED_AI_SYSTEMS,
  agent_registry_entry: SEED_AGENTS,
};
