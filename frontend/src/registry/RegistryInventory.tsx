/**
 * AI asset and agent registry (spec §6.2's first required view).
 *
 * Rebuilt on the shared `DataTable`, which changes one thing that matters
 * beyond appearance: this view used to fetch *every* row of an entity type
 * and filter it in the browser. The platform's own scale target is 10,000
 * registered tools and MCP methods (§9.3), so that approach was wrong at the
 * size the system is designed for. Filtering, sorting and paging now happen
 * server-side, and the page state lives in the URL.
 *
 * The ownership gap - a row with no accountable owner - stays prominent,
 * because UC-01's rule is that "unowned components cannot receive production
 * trust", and a governance reviewer's first question is which rows breach it.
 */

import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";

import { useListQuery, useResource } from "../api/useResource";
import { DataTable, FilterBar } from "../ui/DataTable";
import type { Column, Page } from "../ui/DataTable";
import {
  Card,
  Field,
  FreshnessNote,
  PageHeader,
  PermissionDeniedState,
  StatusBadge,
} from "../ui/primitives";
import {
  ENTITY_TYPE_CONFIGS,
  hasOwnershipGap,
  LIFECYCLE_STATES,
  TRUST_STATES,
} from "./types";
import type { EntityTypeConfig, RegistryEntity } from "./types";

const FILTER_KEYS = ["lifecycle_state", "trust_state"];

export function RegistryInventory() {
  const [searchParams, setSearchParams] = useSearchParams();
  const query = useListQuery(FILTER_KEYS);

  const activeKey = searchParams.get("type") ?? ENTITY_TYPE_CONFIGS[0].key;
  const activeType =
    ENTITY_TYPE_CONFIGS.find((config) => config.key === activeKey) ?? ENTITY_TYPE_CONFIGS[0];

  const selectType = useCallback(
    (config: EntityTypeConfig) => {
      // Switching entity type resets filters and paging: a "trust_state=trusted"
      // selection is meaningless on a type that has no trust state at all.
      const next = new URLSearchParams();
      next.set("type", config.key);
      setSearchParams(next, { replace: true });
    },
    [setSearchParams],
  );

  const { data, loading, error, permissionDenied, fetchedAt, reload } = useResource<
    Page<RegistryEntity>
  >(`/registry/${activeType.resourcePath}`, query.queryParams);

  if (permissionDenied) {
    return <PermissionDeniedState capability="the AI asset registry" />;
  }

  const gapCount = (data?.items ?? []).filter(hasOwnershipGap).length;

  const columns: Column<RegistryEntity>[] = [
    {
      key: "name",
      header: "Name",
      sortable: true,
      render: (row) => (
        <span className="row" style={{ gap: 8 }}>
          <strong>{activeType.displayName(row)}</strong>
          {activeType.hasOwner && hasOwnershipGap(row) ? (
            <StatusBadge value="ownership gap" tone="danger" />
          ) : null}
        </span>
      ),
    },
    ...(activeType.hasOwner
      ? [
          {
            key: "owner",
            header: "Owner",
            sortable: true,
            render: (row: RegistryEntity) =>
              typeof row.owner === "string" && row.owner.trim().length > 0 ? (
                row.owner
              ) : (
                <span className="muted">unassigned</span>
              ),
          },
        ]
      : []),
    ...(activeType.hasLifecycleState
      ? [
          {
            key: "lifecycle_state",
            header: "Lifecycle",
            sortable: true,
            render: (row: RegistryEntity) => <StatusBadge value={String(row.lifecycle_state)} />,
          },
        ]
      : []),
    ...(activeType.hasTrustState
      ? [
          {
            key: "trust_state",
            header: "Trust",
            sortable: true,
            render: (row: RegistryEntity) => <StatusBadge value={String(row.trust_state)} />,
          },
        ]
      : []),
    {
      key: "created_at",
      header: "Registered",
      sortable: true,
      secondary: true,
      render: (row) =>
        typeof row.created_at === "string" ? (
          <time dateTime={row.created_at}>{new Date(row.created_at).toLocaleDateString()}</time>
        ) : (
          <span className="muted">—</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="AI asset registry"
        description="Applications, models, agents, data sources, memory stores, MCP servers and tools."
        actions={<FreshnessNote at={fetchedAt} />}
      />

      <Card>
        <div className="entity-tabs" role="tablist" aria-label="Registry entity type">
          {ENTITY_TYPE_CONFIGS.map((config) => (
            <button
              key={config.key}
              type="button"
              role="tab"
              aria-selected={config.key === activeType.key}
              className={
                config.key === activeType.key ? "entity-tab entity-tab--active" : "entity-tab"
              }
              onClick={() => selectType(config)}
            >
              {config.label}
            </button>
          ))}
        </div>

        <FilterBar onClear={query.clearFilters} canClear={query.hasFilters}>
          {activeType.hasLifecycleState ? (
            <Field label="Lifecycle state" htmlFor="filter-lifecycle">
              <select
                id="filter-lifecycle"
                value={query.filters.lifecycle_state ?? ""}
                onChange={(event) => query.setFilter("lifecycle_state", event.target.value)}
              >
                <option value="">All</option>
                {LIFECYCLE_STATES.map((state) => (
                  <option key={state} value={state}>
                    {state.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </Field>
          ) : null}

          {activeType.hasTrustState ? (
            <Field label="Trust state" htmlFor="filter-trust">
              <select
                id="filter-trust"
                value={query.filters.trust_state ?? ""}
                onChange={(event) => query.setFilter("trust_state", event.target.value)}
              >
                <option value="">All</option>
                {TRUST_STATES.map((state) => (
                  <option key={state} value={state}>
                    {state}
                  </option>
                ))}
              </select>
            </Field>
          ) : null}
        </FilterBar>

        {activeType.hasOwner && gapCount > 0 ? (
          <p className="degraded" role="status">
            <span aria-hidden="true" className="degraded__marker" />
            {gapCount} row{gapCount === 1 ? "" : "s"} on this page has no accountable owner and
            cannot receive production trust.
          </p>
        ) : null}

        <DataTable
          caption={activeType.label}
          columns={columns}
          page={data}
          rowKey={(row) => row.id}
          loading={loading}
          error={error}
          emptyTitle={`No ${activeType.label.toLowerCase()} match these filters`}
          emptyDescription="Register a component, import a fixture, or clear the filters."
          sortState={{ sort: query.sort, order: query.order }}
          onSortChange={query.setSort}
          onOffsetChange={query.setOffset}
          onRetry={reload}
        />
      </Card>
    </>
  );
}
