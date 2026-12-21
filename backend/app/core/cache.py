"""Redis cache/queue abstraction (AG-T009).

Wraps a Redis client so every read/write for organization-owned data goes
through `OrganizationScope.cache_key` (ADR-0004: Redis keys are always
organization-prefixed by construction, never ad hoc). Redis here is
cache/coordination only, never authoritative (ADR-0004) - nothing behind
this module is a system of record; a Redis flush during development is
always safe.
"""

from __future__ import annotations

from typing import cast

import redis

from app.core.config import settings
from app.core.org_scope import OrganizationScope


def get_redis_client() -> redis.Redis:
    """Build a Redis client from `settings.redis_url`. Construction is lazy
    - no connection is opened until the first command."""
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


class OrganizationCache:
    """Organization-scoped string cache operations. Every key is built
    through `scope.cache_key(...)`, so a cross-organization key collision is
    structurally impossible - two organizations calling `.set("theme", ...)`
    always write to two different Redis keys."""

    def __init__(self, client: redis.Redis, scope: OrganizationScope) -> None:
        self._client = client
        self._scope = scope

    def set(self, *parts: str, value: str, ex_seconds: int | None = None) -> None:
        self._client.set(self._scope.cache_key(*parts), value, ex=ex_seconds)

    def get(self, *parts: str) -> str | None:
        result = self._client.get(self._scope.cache_key(*parts))
        return None if result is None else str(result)

    def delete(self, *parts: str) -> None:
        self._client.delete(self._scope.cache_key(*parts))

    def exists(self, *parts: str) -> bool:
        return bool(self._client.exists(self._scope.cache_key(*parts)))


class OrganizationQueue:
    """Organization-scoped Redis list operations, for lightweight
    coordination (e.g. a pending-work list) rather than as a job-processing
    system in its own right - real background jobs run through Arq
    (ADR-0005); this only guarantees the *keys* such coordination uses are
    organization-prefixed the same way cache keys are."""

    def __init__(self, client: redis.Redis, scope: OrganizationScope) -> None:
        self._client = client
        self._scope = scope

    def push(self, *parts: str, value: str) -> None:
        self._client.rpush(self._scope.cache_key(*parts), value)

    def pop(self, *parts: str) -> str | None:
        result = self._client.lpop(self._scope.cache_key(*parts))
        return None if result is None else str(result)

    def length(self, *parts: str) -> int:
        # redis-py's stubs type list-command results as `Awaitable[int] | int`
        # (shared sync/async command mixins); this client is always the sync
        # `redis.Redis`, so the awaitable branch is never actually possible.
        return cast(int, self._client.llen(self._scope.cache_key(*parts)))
