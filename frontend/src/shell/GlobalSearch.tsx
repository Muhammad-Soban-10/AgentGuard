/**
 * Global search (spec §6.1's required shell element, §6.4's rules).
 *
 *   "Search results show matched field/context and never bypass object
 *    authorization."
 *
 * This is a *navigational* search: it does not query a search index of its
 * own, it routes a query to the view that owns that kind of record with the
 * filter already applied. Two consequences, both deliberate:
 *
 * - **It cannot bypass object authorization.** Every result the user
 *   eventually sees is fetched by the destination view through the ordinary,
 *   organization-scoped, permission-checked API - there is no second read
 *   path that could return something the list endpoint would not.
 * - **The matched field is explicit.** Each suggestion states which field it
 *   will search ("correlation ID", "tool name"), so a user is never shown a
 *   result without knowing why it matched.
 */

import { useId, useMemo, useState } from "react";

import { useAuth } from "../auth/AuthContext";
import type { Permission } from "./navigation";
import "./GlobalSearch.css";

interface Target {
  label: string;
  field: string;
  permission: Permission;
  build: (query: string) => string;
}

const TARGETS: Target[] = [
  {
    label: "Gateway decisions",
    field: "correlation ID",
    permission: "read",
    build: (q) => `/gateway?correlation_id=${encodeURIComponent(q)}`,
  },
  {
    label: "Agent sessions",
    field: "session trace",
    permission: "read",
    build: (q) => `/gateway?session_id=${encodeURIComponent(q)}`,
  },
  {
    label: "Audit trail",
    field: "target ID",
    permission: "audit_read",
    build: (q) => `/audit?target_id=${encodeURIComponent(q)}`,
  },
  {
    label: "Memory compartments",
    field: "task ID",
    permission: "read",
    build: (q) => `/memory?task_id=${encodeURIComponent(q)}`,
  },
];

export function GlobalSearch({ onNavigate }: { onNavigate: (to: string) => void }) {
  const { can } = useAuth();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const inputId = useId();
  const listId = useId();

  const available = useMemo(() => TARGETS.filter((target) => can(target.permission)), [can]);
  const trimmed = query.trim();
  const showSuggestions = open && trimmed.length > 0 && available.length > 0;

  const go = (target: Target) => {
    onNavigate(target.build(trimmed));
    setQuery("");
    setOpen(false);
  };

  return (
    <div className="global-search">
      <label className="visually-hidden" htmlFor={inputId}>
        Search by identifier
      </label>
      <input
        id={inputId}
        type="search"
        value={query}
        placeholder="Search a correlation, session, task or target ID…"
        autoComplete="off"
        role="combobox"
        aria-expanded={showSuggestions}
        aria-controls={listId}
        onChange={(event) => {
          setQuery(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(event) => {
          if (event.key === "Escape") setOpen(false);
          if (event.key === "Enter" && trimmed && available.length > 0) {
            event.preventDefault();
            go(available[0]);
          }
        }}
      />

      {showSuggestions ? (
        <ul className="global-search__results" id={listId} role="listbox">
          {available.map((target) => (
            <li key={target.label} role="option" aria-selected="false">
              <button type="button" onClick={() => go(target)}>
                <span className="global-search__target">{target.label}</span>
                <span className="muted global-search__field">
                  match on {target.field}: <span className="mono">{trimmed}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
