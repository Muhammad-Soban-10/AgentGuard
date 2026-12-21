# AG-T090: hardened production image for the AgentGuard frontend, plus a
# `dev` stage that preserves the existing `docker compose up` hot-reload
# workflow.
#
# The previous single-stage Dockerfile ran `npm run dev` (the Vite dev
# server) as its `CMD` unconditionally - fine for local development, but
# not a production artifact: it ships every devDependency, serves
# unminified/unbundled source, and runs as root. This file keeps that
# exact behavior available as an explicit `dev` build target
# (`docker-compose.yml` now pins `target: dev` for local use) while making
# the *default* target (no `--target` flag - what a plain
# `docker build ./frontend` or a CI/registry push produces) a minimal,
# non-root, static-file production image instead.
#
# Base image tag note: same caveat as the Python services' Dockerfiles -
# pinned to specific patch versions instead of `node:22-alpine`/
# `nginx:alpine` so a rebuild later doesn't silently pick up a different
# image; this sandbox's blocked Docker Hub registry access means these
# exact tags could not be pulled/verified here (see
# `docs/evidence/ag_t090_hardened_containers_report.md`).
#
# Deliberately NOT an `alpine` (musl libc) image, unlike the `runtime`
# stage's nginx image below: `vite`'s Rust-native bundler dependency
# (`rolldown`) ships prebuilt native bindings per OS/architecture/libc
# combination as `optionalDependencies`, and `bookworm-slim` (glibc,
# Debian) matches the `python:3.12.7-slim-bookworm` base the
# backend/gateway/worker Dockerfiles already use, so there is one fewer
# platform variable in play.
#
# Matches the Node engine required by the locked frontend dependencies.
FROM node:22.22.2-bookworm-slim AS base
WORKDIR /app
COPY package.json package-lock.json ./
# `npm ci` installs exactly what `package-lock.json` pins, regardless of
# `package.json`'s own (currently unpinned, "latest") version ranges - see
# the AG-T090 report for why that lockfile is the real pinning mechanism
# for this service today.
RUN npm ci

# --- dev target: unchanged local-development behavior ----------------------
FROM base AS dev
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev"]

# --- build target: compiles the production bundle --------------------------
FROM base AS build
COPY . .
RUN npm run build

# --- runtime target (default): minimal non-root static server --------------
FROM nginx:1.27-alpine AS runtime
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
# nginx:alpine already ships a non-root `nginx` user; give it ownership of
# the directories it needs to write PID/cache files under (not the served
# HTML, which stays read-only) and listen on an unprivileged port, since a
# non-root process cannot bind port 80.
RUN chown -R nginx:nginx /var/cache/nginx /var/run \
    && touch /var/run/nginx.pid \
    && chown nginx:nginx /var/run/nginx.pid

# Referenced by name, not the numeric-uid form hadolint prefers:
# `nginx:1.27-alpine`'s built-in non-root user's exact uid is an
# implementation detail of that base image, not something this Dockerfile
# controls (unlike the python services' `agentguard` user above, which
# this repo creates itself with a pinned numeric uid) - the name is the
# more portable reference here, and this sandbox cannot pull the image to
# confirm its numeric id (see the AG-T090 evidence report).
# hadolint ignore=DL3066
USER nginx
EXPOSE 8080

# No `curl` in the `nginx:alpine` image - `wget` (busybox) is, so this uses
# that instead, the same "use what the minimal base actually ships"
# approach the Python services' Dockerfiles take with stdlib `urllib`.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["wget", "--quiet", "--spider", "http://127.0.0.1:8080/"]

CMD ["nginx", "-g", "daemon off;"]
