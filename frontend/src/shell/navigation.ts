/**
 * The navigation model behind the left sidebar (spec §6.2).
 *
 * §6.2 names ten required primary views. Each one appears here exactly once,
 * with the permission it needs, so the sidebar and the router are generated
 * from a single source rather than drifting apart.
 *
 * `permission` only controls *presentation*: §6.1 is explicit that "the
 * backend remains authoritative for authorization; UI controls only improve
 * presentation". Hiding a link the user cannot use is a courtesy; the API
 * refuses the call regardless.
 */

export type Permission =
  | "read"
  | "policy_edit"
  | "approval"
  | "connector_admin"
  | "action_execution"
  | "audit_read";

export interface NavItem {
  to: string;
  label: string;
  /** Short description used as the link's accessible description. */
  description: string;
  permission: Permission;
  icon: string;
}

export interface NavSection {
  id: string;
  label: string;
  items: NavItem[];
}

/**
 * Icons are single glyphs drawn from the Unicode geometric/symbol blocks, so
 * nothing is fetched from an icon CDN (§6.6). They are always
 * `aria-hidden`; the link's text is the accessible name.
 */
export const NAV_SECTIONS: NavSection[] = [
  {
    id: "overview",
    label: "Overview",
    items: [
      {
        to: "/",
        label: "Dashboard",
        description: "Risk, sessions, blocked actions and control coverage",
        permission: "read",
        icon: "◉",
      },
    ],
  },
  {
    id: "inventory",
    label: "Inventory",
    items: [
      {
        to: "/registry",
        label: "AI asset registry",
        description: "Applications, models, agents, data and memory stores",
        permission: "read",
        icon: "▤",
      },
      {
        to: "/mcp-trust",
        label: "MCP & tool trust",
        description: "Registered MCP servers, tools and their trust state",
        permission: "read",
        icon: "⬡",
      },
    ],
  },
  {
    id: "runtime",
    label: "Runtime",
    items: [
      {
        to: "/gateway",
        label: "Gateway decisions",
        description: "Live stream of observed gateway events",
        permission: "read",
        icon: "⇄",
      },
      {
        to: "/sessions",
        label: "Agent sessions",
        description: "Identity-bound sessions, delegation and effective scope",
        permission: "read",
        icon: "◈",
      },
      {
        to: "/knowledge",
        label: "Document Q&A",
        description: "Search private documents and ask a local language model",
        permission: "connector_admin",
        icon: "◫",
      },
      {
        to: "/prompt-rag",
        label: "Prompt & RAG security",
        description: "Inspect prompts and retrieved context for manipulation",
        permission: "read",
        icon: "✎",
      },
      {
        to: "/tool-authorization",
        label: "Tool authorization",
        description: "Per-action policy decisions and execution tokens",
        permission: "read",
        icon: "⚟",
      },
      {
        to: "/memory",
        label: "Memory & multi-agent",
        description: "Compartments, contamination and agent-to-agent messages",
        permission: "read",
        icon: "❏",
      },
    ],
  },
  {
    id: "oversight",
    label: "Oversight",
    items: [
      {
        to: "/approvals",
        label: "Approval inbox",
        description: "High-risk actions awaiting human review",
        permission: "approval",
        icon: "✓",
      },
      {
        to: "/output-dlp",
        label: "Output & data-loss",
        description: "Redacted, quarantined and blocked output findings",
        permission: "read",
        icon: "⛊",
      },
      {
        to: "/investigation",
        label: "Investigation",
        description: "Findings, incidents, assurance runs and exports",
        permission: "read",
        icon: "⌕",
      },
      {
        to: "/audit",
        label: "Audit trail",
        description: "Append-only record of every privileged action",
        permission: "audit_read",
        icon: "☰",
      },
    ],
  },
  {
    id: "administration",
    label: "Administration",
    items: [
      {
        to: "/policies",
        label: "Policy administration",
        description: "Versioned policy editor, preview, test and activation",
        permission: "policy_edit",
        icon: "⚖",
      },
      {
        to: "/connectors",
        label: "Connectors",
        description: "Declared capabilities, health and synchronization",
        permission: "connector_admin",
        icon: "⇵",
      },
    ],
  },
];

export const ALL_NAV_ITEMS: NavItem[] = NAV_SECTIONS.flatMap((section) => section.items);

/** Role -> permissions, mirroring the backend's own matrix. */
const ROLE_PERMISSIONS: Record<string, Permission[]> = {
  viewer: ["read"],
  analyst: ["read"],
  approver: ["read", "approval"],
  auditor: ["read", "audit_read"],
  admin: ["read", "policy_edit", "approval", "connector_admin", "action_execution", "audit_read"],
  organization_admin: [
    "read",
    "policy_edit",
    "approval",
    "connector_admin",
    "action_execution",
    "audit_read",
  ],
};

export function permissionsForRoles(roles: string[]): Set<Permission> {
  const result = new Set<Permission>();
  for (const role of roles) {
    for (const permission of ROLE_PERMISSIONS[role] ?? []) {
      result.add(permission);
    }
  }
  return result;
}
