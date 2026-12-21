/**
 * Data-loading hooks shared by every view.
 *
 * `useResource` gives the four states §6.1 makes mandatory - loading, error,
 * permission-denied and loaded - from one place, so no view has to invent its
 * own. It also cancels an in-flight request when its inputs change, which is
 * what stops a slow first request from overwriting a fast second one and
 * showing a stale page under a new filter.
 *
 * `useListQuery` keeps list state (page offset, sort, filters) *in the URL*,
 * which §6.4 asks for: "Filters can be cleared, represented in the URL where
 * practical and preserved when moving between list/detail views." Putting it
 * in the URL rather than component state is what makes a filtered view
 * linkable, back-button-correct and restored on return from a detail page.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ApiError, apiFetch, describeError } from "./client";
import { useAuth } from "../auth/AuthContext";

export interface ResourceState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  /** Set when the backend refused for lack of permission (§6.1). */
  permissionDenied: boolean;
  /** When the currently-held data was fetched - drives freshness notes. */
  fetchedAt: Date | null;
  reload: () => void;
}

interface FetchOutcome<T> {
  /** Identifies the request this outcome belongs to. */
  key: string;
  data: T | null;
  error: string | null;
  permissionDenied: boolean;
  fetchedAt: Date;
}

export function useResource<T>(
  path: string,
  query?: Record<string, string | number | boolean | null | undefined>,
): ResourceState<T> {
  const { token } = useAuth();
  const [outcome, setOutcome] = useState<FetchOutcome<T> | null>(null);
  const [nonce, setNonce] = useState(0);

  // Serialized so the effect below re-runs on a *value* change rather than on
  // every render's new object identity.
  const querySignature = JSON.stringify(query ?? {});
  const requestKey = `${token ?? ""}|${path}|${querySignature}|${nonce}`;

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();

    apiFetch<T>(path, {
      token,
      query: JSON.parse(querySignature) as Record<string, string>,
      signal: controller.signal,
    })
      .then((result) => {
        if (controller.signal.aborted) return;
        setOutcome({
          key: requestKey,
          data: result,
          error: null,
          permissionDenied: false,
          fetchedAt: new Date(),
        });
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return;
        setOutcome({
          key: requestKey,
          data: null,
          error: describeError(caught),
          permissionDenied: caught instanceof ApiError && caught.isPermissionDenied,
          fetchedAt: new Date(),
        });
      });

    return () => controller.abort();
  }, [path, querySignature, token, nonce, requestKey]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);

  // `loading` is *derived* from whether the held outcome belongs to the
  // request currently in flight, rather than being a separate state set at
  // the top of the effect. Setting state synchronously in an effect body
  // costs an extra cascading render for no benefit, and React's own lint
  // rule (`react-hooks/set-state-in-effect`) flags it.
  const isCurrent = outcome?.key === requestKey;
  const loading = Boolean(token) && !isCurrent;

  return {
    // The last successful payload is kept while a refresh is in flight, so a
    // filter change dims the table rather than blanking the screen.
    data: outcome?.data ?? null,
    loading,
    error: isCurrent ? (outcome?.error ?? null) : null,
    permissionDenied: isCurrent ? (outcome?.permissionDenied ?? false) : false,
    fetchedAt: outcome?.fetchedAt ?? null,
    reload,
  };
}

export interface ListQuery {
  offset: number;
  limit: number;
  sort: string | null;
  order: "asc" | "desc";
  filters: Record<string, string>;
  setOffset: (offset: number) => void;
  setSort: (next: { sort: string | null; order: "asc" | "desc" }) => void;
  setFilter: (key: string, value: string) => void;
  clearFilters: () => void;
  hasFilters: boolean;
  /** Ready to spread into `useResource`'s query argument. */
  queryParams: Record<string, string | number>;
}

const RESERVED = new Set(["offset", "limit", "sort", "order"]);

export function useListQuery(filterKeys: string[], defaultLimit = 25): ListQuery {
  const [searchParams, setSearchParams] = useSearchParams();

  const offset = Number(searchParams.get("offset") ?? 0) || 0;
  const limit = Number(searchParams.get("limit") ?? defaultLimit) || defaultLimit;
  const sort = searchParams.get("sort");
  const order = searchParams.get("order") === "asc" ? "asc" : "desc";

  const filters = useMemo(() => {
    const result: Record<string, string> = {};
    for (const key of filterKeys) {
      const value = searchParams.get(key);
      if (value) result[key] = value;
    }
    return result;
  }, [filterKeys, searchParams]);

  const update = useCallback(
    (mutate: (params: URLSearchParams) => void) => {
      const next = new URLSearchParams(searchParams);
      mutate(next);
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  const setOffset = useCallback(
    (value: number) =>
      update((params) => {
        if (value <= 0) params.delete("offset");
        else params.set("offset", String(value));
      }),
    [update],
  );

  const setSort = useCallback(
    (next: { sort: string | null; order: "asc" | "desc" }) =>
      update((params) => {
        if (next.sort) params.set("sort", next.sort);
        else params.delete("sort");
        params.set("order", next.order);
        // A re-sort invalidates the current offset: page 3 of an ascending
        // list is not page 3 of a descending one.
        params.delete("offset");
      }),
    [update],
  );

  const setFilter = useCallback(
    (key: string, value: string) =>
      update((params) => {
        if (value) params.set(key, value);
        else params.delete(key);
        // Any filter change resets paging - the old offset may be past the
        // end of the new, smaller result set.
        params.delete("offset");
      }),
    [update],
  );

  const clearFilters = useCallback(
    () =>
      update((params) => {
        for (const key of Array.from(params.keys())) {
          if (!RESERVED.has(key)) params.delete(key);
        }
        params.delete("offset");
      }),
    [update],
  );

  const queryParams = useMemo(() => {
    const params: Record<string, string | number> = { limit, offset };
    if (sort) {
      params.sort = sort;
      params.order = order;
    }
    return { ...params, ...filters };
  }, [filters, limit, offset, order, sort]);

  return {
    offset,
    limit,
    sort,
    order,
    filters,
    setOffset,
    setSort,
    setFilter,
    clearFilters,
    hasFilters: Object.keys(filters).length > 0,
    queryParams,
  };
}
