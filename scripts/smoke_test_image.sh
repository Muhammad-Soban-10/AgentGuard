#!/usr/bin/env bash
# Container smoke test (spec §11.2: "Container build and smoke test before
# release tagging"; §11.4: "health checks").
#
# Starts one built image and waits for it to report healthy on its own health
# endpoint. This is deliberately a *runtime* check rather than a lint of the
# Dockerfile: an image can build perfectly and still fail to start because a
# dependency is missing from the final stage, an entrypoint path is wrong, or
# the non-root user cannot write somewhere it needs to.
#
# Usage: scripts/smoke_test_image.sh <image> <service>
set -euo pipefail

IMAGE="${1:?usage: smoke_test_image.sh <image> <service>}"
SERVICE="${2:?usage: smoke_test_image.sh <image> <service>}"

case "$SERVICE" in
  backend)  PORT=8000; PATH_="/health/live" ;;
  gateway)  PORT=8010; PATH_="/health/live" ;;
  frontend) PORT=8080; PATH_="/" ;;
  *)
    echo "No smoke test defined for service '$SERVICE'." >&2
    echo "The worker has no HTTP surface; it is covered by its own test suite." >&2
    exit 2
    ;;
esac

CONTAINER="agentguard-smoke-${SERVICE}-$$"

cleanup() {
  # Always print the container's logs on failure: a smoke test that fails
  # without showing why costs more time than it saves.
  if [ "${SMOKE_OK:-0}" != "1" ]; then
    echo "--- container logs ---" >&2
    docker logs "$CONTAINER" 2>&1 | tail -50 >&2 || true
  fi
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "Starting $IMAGE ..."
# A deliberately minimal environment: the smoke test proves the image starts
# and serves its liveness endpoint, not that it can reach a database. Anything
# requiring Postgres/Redis belongs in the integration profile.
docker run -d --name "$CONTAINER" \
  -e APP_ENV=test \
  -e DATABASE_URL="postgresql+psycopg://agentguard:agentguard@127.0.0.1:5432/agentguard" \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -p "127.0.0.1:${PORT}:${PORT}" \
  "$IMAGE" >/dev/null

DEADLINE=$((SECONDS + 60))
until curl -fsS "http://127.0.0.1:${PORT}${PATH_}" >/dev/null 2>&1; do
  if [ "$SECONDS" -ge "$DEADLINE" ]; then
    echo "FAIL: $SERVICE did not answer ${PATH_} within 60s" >&2
    exit 1
  fi
  if ! docker ps --filter "name=$CONTAINER" --filter "status=running" --quiet | grep -q .; then
    echo "FAIL: $SERVICE container exited before becoming ready" >&2
    exit 1
  fi
  sleep 2
done

echo "OK: $SERVICE answered ${PATH_}"

# The image must not run as root (§11.4: "Non-root containers where
# practical"). Checking it here means a Dockerfile regression is caught by
# the same gate that proves the image starts.
USER_ID="$(docker exec "$CONTAINER" id -u 2>/dev/null || echo "unknown")"
if [ "$USER_ID" = "0" ]; then
  echo "FAIL: $SERVICE runs as root (uid 0)" >&2
  exit 1
fi
echo "OK: $SERVICE runs as non-root (uid $USER_ID)"

SMOKE_OK=1
