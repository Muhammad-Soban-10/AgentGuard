"""AG-T090: container `HEALTHCHECK` probe for the worker process.

The worker has no HTTP server to poll, so liveness is checked the same way
an operator would check it manually: read the real heartbeat key
`worker.py`'s own `heartbeat_once()` writes to Redis on every successful
poll loop iteration (`agentguard:starter:worker:last_seen`, set with a 60s
TTL). If that key is missing or its value is older than `_STALE_AFTER_
SECONDS`, the process loop has stopped making progress - stuck, crashed
into an unhandled exception, or lost its Redis connection - and Docker
should report the container unhealthy. This intentionally reads the exact
same key the running worker process writes, rather than opening a second
Redis connection to run its own probe-only write, so a false-healthy
report (the healthcheck's own connection works, but the worker loop itself
is stuck) is not possible.
"""

from __future__ import annotations

import sys
import time

import redis
from settings import settings

_HEARTBEAT_KEY = "agentguard:starter:worker:last_seen"
_STALE_AFTER_SECONDS = 90  # generous vs. the 15s poll / 60s TTL, to absorb GC/scheduling jitter


def main() -> int:
    try:
        client = redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        raw = client.get(_HEARTBEAT_KEY)
    except redis.RedisError:
        return 1
    if raw is None:
        return 1
    try:
        last_seen = float(raw)
    except (TypeError, ValueError):
        return 1
    return 0 if (time.time() - last_seen) < _STALE_AFTER_SECONDS else 1


if __name__ == "__main__":
    sys.exit(main())
