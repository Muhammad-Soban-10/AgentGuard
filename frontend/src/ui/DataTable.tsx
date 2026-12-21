/**
 * The shared list surface (spec §6.4).
 *
 *   "Large lists use server-side pagination, sorting and filters."
 *   "Filters can be cleared, represented in the URL where practical and
 *    preserved when moving between list/detail views."
 *   "Exports respect the active organization, filters, role and evidence
 *    permissions."
 *
 * `DataTable` renders a page that the *server* produced - it never slices a
 * full result set in the browser, because the platform's own scale target is
 * 10,000 registered tools and an in-browser filter over that is neither
 * correct nor fast. It takes a `Page<T>` envelope straight from the API and
 * reports sort/page intent back to the caller, which stores that intent in
 * the URL (see `useListQuery`).
 *
 * Accessibility notes that are easy to get wrong and are handled here:
 * - the sortable column header is a real `<button>` inside `<th>`, carrying
 *   `aria-sort`, so a screen reader announces both the control and the
 *   current sort state;
 * - the live region announces result counts on change, so a keyboard user
 *   who filters is told what happened rather than having to discover it;
 * - on narrow viewports each row becomes a definition-style card with its
 *   column label rendered from `data-label`, instead of a horizontally
 *   scrolling table.
 */

import type { ReactNode } from "react";

import { Button, EmptyState, ErrorState, LoadingState } from "./primitives";
import "./DataTable.css";

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
  next_offset: number | null;
}

export interface Column<T> {
  /** Stable key; also the `sort` value sent to the API when `sortable`. */
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  sortable?: boolean;
  /** Hide on narrow viewports when the column is secondary. */
  secondary?: boolean;
}

export interface SortState {
  sort: string | null;
  order: "asc" | "desc";
}

export function DataTable<T>({
  caption,
  columns,
  page,
  rowKey,
  loading,
  error,
  emptyTitle,
  emptyDescription,
  sortState,
  onSortChange,
  onOffsetChange,
  onRetry,
}: {
  caption: string;
  columns: Column<T>[];
  page: Page<T> | null;
  rowKey: (row: T) => string;
  loading: boolean;
  error: string | null;
  emptyTitle: string;
  emptyDescription?: string;
  sortState?: SortState;
  onSortChange?: (next: SortState) => void;
  onOffsetChange?: (offset: number) => void;
  onRetry?: () => void;
}) {
  if (error) {
    return <ErrorState message={error} onRetry={onRetry} />;
  }
  if (loading && !page) {
    return <LoadingState label={`Loading ${caption.toLowerCase()}…`} />;
  }
  if (!page || page.total === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  const from = page.offset + 1;
  const to = page.offset + page.items.length;
  const hasPrevious = page.offset > 0;
  const hasNext = page.next_offset !== null;

  const toggleSort = (key: string) => {
    if (!onSortChange) return;
    const isCurrent = sortState?.sort === key;
    onSortChange({
      sort: key,
      order: isCurrent && sortState?.order === "desc" ? "asc" : "desc",
    });
  };

  return (
    <div className="data-table" data-loading={loading ? "true" : undefined}>
      <p className="visually-hidden" role="status" aria-live="polite">
        {`${caption}: showing ${from} to ${to} of ${page.total}`}
      </p>

      <div className="data-table__scroll">
        <table>
          <caption className="visually-hidden">{caption}</caption>
          <thead>
            <tr>
              {columns.map((column) => {
                const isSorted = sortState?.sort === column.key;
                const ariaSort = isSorted
                  ? sortState?.order === "asc"
                    ? "ascending"
                    : "descending"
                  : "none";
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={column.sortable ? ariaSort : undefined}
                    data-secondary={column.secondary ? "true" : undefined}
                  >
                    {column.sortable && onSortChange ? (
                      <button
                        type="button"
                        className="data-table__sort"
                        onClick={() => toggleSort(column.key)}
                      >
                        {column.header}
                        <span aria-hidden="true" className="data-table__sort-icon">
                          {isSorted ? (sortState?.order === "asc" ? "▲" : "▼") : "↕"}
                        </span>
                      </button>
                    ) : (
                      column.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {page.items.map((row) => (
              <tr key={rowKey(row)}>
                {columns.map((column) => (
                  <td
                    key={column.key}
                    data-label={column.header}
                    data-secondary={column.secondary ? "true" : undefined}
                  >
                    {column.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <nav className="data-table__pager" aria-label={`${caption} pagination`}>
        <p className="muted">
          {from}–{to} of {page.total}
        </p>
        <div className="row">
          <Button
            variant="secondary"
            disabled={!hasPrevious || !onOffsetChange}
            onClick={() => onOffsetChange?.(Math.max(0, page.offset - page.limit))}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            disabled={!hasNext || !onOffsetChange}
            onClick={() => onOffsetChange?.(page.next_offset ?? page.offset)}
          >
            Next
          </Button>
        </div>
      </nav>
    </div>
  );
}

/**
 * The filter bar every list view puts above its table. Renders its own
 * "Clear filters" control, which §6.4 requires and which is easy to omit
 * when each view builds its own bar.
 */
export function FilterBar({
  children,
  onClear,
  canClear,
}: {
  children: ReactNode;
  onClear?: () => void;
  canClear?: boolean;
}) {
  return (
    <div className="filter-bar" role="search">
      {children}
      {onClear ? (
        <Button variant="ghost" onClick={onClear} disabled={!canClear}>
          Clear filters
        </Button>
      ) : null}
    </div>
  );
}
