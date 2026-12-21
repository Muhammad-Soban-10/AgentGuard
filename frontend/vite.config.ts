/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // Every module under `src/*/api.ts` calls a same-origin `/api/v1/...`
  // path deliberately, per each of those files' own comment ("same-origin
  // `/api/v1` in the deployed compose setup, so no separate configuration
  // is needed for local dev") - but that assumption was never actually
  // wired up anywhere: the Vite dev server has no proxy, and the
  // production `nginx.conf` (this Dockerfile's `runtime` target) only
  // serves static files with a SPA fallback, no reverse-proxy block. Every
  // one of this repo's frontend tests mocks `fetch` directly, so nothing
  // ever exercised a real browser-to-backend call against either dev or
  // prod - this gap only surfaced when the app was actually opened in a
  // browser against the real `docker compose` stack for the first time.
  // `api` below is the backend service's own hostname on the compose
  // network (`docker-compose.yml`'s `api` service, port 8000) - reachable
  // from the Vite dev server process running inside the `frontend`
  // container, not from the browser directly, which is exactly why a
  // server-side proxy (not a client-side base URL) is the right fix here.
  server: {
    proxy: {
      "^/local-login$": {
        target: "http://keycloak:8080",
        changeOrigin: true,
        rewrite: () => "/realms/agentguard-dev/protocol/openid-connect/token",
      },
      "/api": {
        target: "http://api:8000",
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    // Component tests only. `e2e/` holds Playwright specs, which import
    // `@playwright/test` and drive a real browser - Vitest collecting them
    // would fail on the import, not on anything meaningful.
    include: ["src/**/*.{test,spec}.{ts,tsx}"],
  },
});
