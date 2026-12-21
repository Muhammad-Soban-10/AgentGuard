import type { EntityTypeConfig, RegistryEntity } from "./types";

// API_BASE_URL matches the gateway/compose convention already documented in
// App.tsx's starter shell ("/api/v1/system/info") and .env.example's
// API_BASE_URL - same-origin `/api/v1` in the deployed compose setup, so no
// separate configuration is needed for local dev.
const API_BASE = "/api/v1/registry";

export class RegistryApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "RegistryApiError";
    this.status = status;
  }
}

export async function fetchRegistryEntities(
  config: EntityTypeConfig,
  token: string,
): Promise<RegistryEntity[]> {
  const response = await fetch(`${API_BASE}/${config.resourcePath}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) {
    const body = await response.text().catch(() => "");
    throw new RegistryApiError(
      response.status,
      `failed to load ${config.label}: ${response.status} ${body}`.trim(),
    );
  }
  const data: unknown = await response.json();
  if (!Array.isArray(data)) {
    throw new RegistryApiError(response.status, `unexpected response shape for ${config.label}`);
  }
  return data as RegistryEntity[];
}
