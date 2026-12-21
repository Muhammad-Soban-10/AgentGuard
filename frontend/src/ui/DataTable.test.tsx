import { fireEvent, render, screen, within } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";

import { DataTable } from "./DataTable";
import type { Column, Page } from "./DataTable";

/**
 * §6.4 evidence for the shared list surface.
 *
 * The properties that matter are the ones a hand-rolled table usually gets
 * wrong: paging reports the server's own offsets rather than recomputing
 * them, sorting announces its state to assistive technology, and the six
 * mandatory display states (§6.1) are distinguishable from one another.
 */

interface Row {
  id: string;
  name: string;
  severity: string;
}

const COLUMNS: Column<Row>[] = [
  { key: "name", header: "Name", sortable: true, render: (row) => row.name },
  { key: "severity", header: "Severity", sortable: true, render: (row) => row.severity },
];

function page(overrides: Partial<Page<Row>> = {}): Page<Row> {
  return {
    items: [
      { id: "1", name: "Alpha", severity: "high" },
      { id: "2", name: "Beta", severity: "low" },
    ],
    total: 5,
    limit: 2,
    offset: 0,
    next_offset: 2,
    ...overrides,
  };
}

function renderTable(props: Partial<Parameters<typeof DataTable<Row>>[0]> = {}) {
  return render(
    <DataTable<Row>
      caption="Findings"
      columns={COLUMNS}
      page={page()}
      rowKey={(row) => row.id}
      loading={false}
      error={null}
      emptyTitle="No findings"
      {...props}
    />,
  );
}

describe("DataTable", () => {
  it("renders the page the server returned", () => {
    renderTable();
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
  });

  it("reports the server's own range and total, not a recomputed one", () => {
    renderTable();
    expect(screen.getByText("1–2 of 5")).toBeInTheDocument();
  });

  it("announces the visible range to assistive technology", () => {
    renderTable();
    expect(screen.getByRole("status")).toHaveTextContent("showing 1 to 2 of 5");
  });

  it("advances to the offset the server supplied rather than guessing", () => {
    const onOffsetChange = vi.fn();
    renderTable({ onOffsetChange });

    const pager = screen.getByRole("navigation", { name: /pagination/i });
    fireEvent.click(within(pager).getByRole("button", { name: "Next" }));

    expect(onOffsetChange).toHaveBeenCalledWith(2);
  });

  it("disables Next on the last page", () => {
    renderTable({ page: page({ offset: 4, next_offset: null, items: [] }) });
    const pager = screen.getByRole("navigation", { name: /pagination/i });
    expect(within(pager).getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("disables Previous on the first page", () => {
    renderTable({ onOffsetChange: vi.fn() });
    const pager = screen.getByRole("navigation", { name: /pagination/i });
    expect(within(pager).getByRole("button", { name: "Previous" })).toBeDisabled();
  });

  it("exposes sort state through aria-sort, not colour", () => {
    renderTable({
      sortState: { sort: "name", order: "asc" },
      onSortChange: vi.fn(),
    });

    expect(screen.getByRole("columnheader", { name: /Name/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
    expect(screen.getByRole("columnheader", { name: /Severity/ })).toHaveAttribute(
      "aria-sort",
      "none",
    );
  });

  it("toggles direction when the active sort column is clicked again", () => {
    const onSortChange = vi.fn();
    renderTable({ sortState: { sort: "name", order: "desc" }, onSortChange });

    fireEvent.click(screen.getByRole("button", { name: /Name/ }));

    expect(onSortChange).toHaveBeenCalledWith({ sort: "name", order: "asc" });
  });

  it("starts a new column descending", () => {
    const onSortChange = vi.fn();
    renderTable({ sortState: { sort: "name", order: "asc" }, onSortChange });

    fireEvent.click(screen.getByRole("button", { name: /Severity/ }));

    expect(onSortChange).toHaveBeenCalledWith({ sort: "severity", order: "desc" });
  });

  it("shows the empty state rather than an empty table", () => {
    renderTable({ page: page({ items: [], total: 0, next_offset: null }) });
    expect(screen.getByText("No findings")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows an error state, with a retry, instead of a blank table", () => {
    const onRetry = vi.fn();
    renderTable({ error: "The API is unreachable", onRetry });

    expect(screen.getByRole("alert")).toHaveTextContent("The API is unreachable");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalled();
  });

  it("shows loading only on first load, keeping the page visible on refresh", () => {
    const { rerender } = renderTable({ page: null, loading: true });
    expect(screen.getByRole("status")).toHaveTextContent(/Loading findings/i);

    // A refresh with data already present must not blank the table out.
    rerender(
      <DataTable<Row>
        caption="Findings"
        columns={COLUMNS}
        page={page()}
        rowKey={(row) => row.id}
        loading
        error={null}
        emptyTitle="No findings"
      />,
    );
    expect(screen.getByText("Alpha")).toBeInTheDocument();
  });

  it("gives every cell its column label for the stacked mobile layout", () => {
    renderTable();
    const cell = screen.getByText("Alpha");
    expect(cell).toHaveAttribute("data-label", "Name");
  });

  it("has no axe violations", async () => {
    const { container } = render(
      <main>
        <h1>Findings</h1>
        <DataTable<Row>
          caption="Findings"
          columns={COLUMNS}
          page={page()}
          rowKey={(row) => row.id}
          loading={false}
          error={null}
          emptyTitle="No findings"
          sortState={{ sort: "name", order: "asc" }}
          onSortChange={() => {}}
          onOffsetChange={() => {}}
        />
      </main>,
    );

    const results = await axe(container);
    expect(results.violations).toEqual([]);
  });
});
