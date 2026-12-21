/**
 * The single typed API client (spec §6.1).
 *
 *   "All remote data is accessed through a typed API client. Components must
 *    not construct undocumented URLs."
 *
 * Every request in the application goes through `apiFetch`. That gives one
 * place to attach the bearer token, one place to parse the backend's §5.5
 * error envelope, and one place that knows the `/api/v1` base - so a
 * component cannot drift onto an undocumented path.
 *
 * `ApiError` carries the envelope's stable `code` and `request_id`, not just
 * a message: `code` is what the UI branches on (a 403 renders the
 * permission-denied state, not a generic failure), and `request_id` is what a
 * user quotes to an operator.
 */

const API_BASE = "/api/v1";

export interface ApiErrorDetail {
  field: string | null;
  reason: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: ApiErrorDetail[];

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string | null,
    details: ApiErrorDetail[],
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }

  /** A 403 is a permission state, not a failure to retry (§6.1). */
  get isPermissionDenied(): boolean {
    return this.status === 403;
  }

  get isUnauthenticated(): boolean {
    return this.status === 401;
  }
}

interface ErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
    details?: ApiErrorDetail[];
  };
}

async function toApiError(response: Response): Promise<ApiError> {
  let envelope: ErrorEnvelope = {};
  try {
    envelope = (await response.json()) as ErrorEnvelope;
  } catch {
    // A non-JSON error body (a proxy timeout page, say) is still a real
    // failure; fall through to the status-derived defaults below.
  }
  const error = envelope.error ?? {};
  return new ApiError(
    response.status,
    error.code ?? `http_${response.status}`,
    error.message ?? `Request failed with status ${response.status}`,
    error.request_id ?? response.headers.get("x-request-id"),
    error.details ?? [],
  );
}

export interface RequestOptions {
  token: string;
  method?: "PUT" | "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  /** Query parameters; `null`/`undefined`/`""` values are omitted. */
  query?: Record<string, string | number | boolean | null | undefined>;
  signal?: AbortSignal;
}

export function buildPath(path: string, query?: RequestOptions["query"]): string {
  const url = `${API_BASE}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined || value === "") continue;
    params.set(key, String(value));
  }
  const serialized = params.toString();
  return serialized ? `${url}?${serialized}` : url;
}

export async function apiFetch<T>(path: string, options: RequestOptions): Promise<T> {
  const { token, method = "GET", body, query, signal } = options;
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";

  const response = await fetch(buildPath(path, query), {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    throw await toApiError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

/** Turn any thrown value into a message safe to render. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "An unexpected error occurred";
}
