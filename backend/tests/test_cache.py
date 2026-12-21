"""AG-T009 evidence: isolation tests for cache/queue keys (Redis).

Runs against a real, throwaway `redis-server` process (see
`redis_client`/`redis_test_url` in conftest.py) rather than a mock of the
Redis protocol.
"""

from __future__ import annotations

import uuid
from typing import cast

import redis as redis_lib

from app.core.cache import OrganizationCache, OrganizationQueue, get_redis_client
from app.core.org_scope import OrganizationContext, OrganizationScope

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()


def _cache(client: redis_lib.Redis, org: uuid.UUID) -> OrganizationCache:
    return OrganizationCache(client, OrganizationScope(OrganizationContext(org)))


def _queue(client: redis_lib.Redis, org: uuid.UUID) -> OrganizationQueue:
    return OrganizationQueue(client, OrganizationScope(OrganizationContext(org)))


def test_get_redis_client_builds_without_connecting() -> None:
    client = get_redis_client()
    assert client is not None


def test_set_and_get_round_trips_within_one_organization(redis_client: redis_lib.Redis) -> None:
    cache = _cache(redis_client, ORG_A)
    cache.set("theme", value="dark")
    assert cache.get("theme") == "dark"


def test_get_of_an_unset_key_is_none(redis_client: redis_lib.Redis) -> None:
    assert _cache(redis_client, ORG_A).get("nonexistent") is None


def test_same_key_parts_are_isolated_across_organizations(redis_client: redis_lib.Redis) -> None:
    cache_a = _cache(redis_client, ORG_A)
    cache_b = _cache(redis_client, ORG_B)

    cache_a.set("theme", value="dark")

    # Org B never sees org A's value under the identical logical key.
    assert cache_b.get("theme") is None

    cache_b.set("theme", value="light")
    assert cache_a.get("theme") == "dark"
    assert cache_b.get("theme") == "light"


def test_the_underlying_redis_keys_are_actually_distinct(redis_client: redis_lib.Redis) -> None:
    cache_a = _cache(redis_client, ORG_A)
    cache_b = _cache(redis_client, ORG_B)
    cache_a.set("theme", value="dark")
    cache_b.set("theme", value="light")

    keys = sorted(str(k) for k in cast(list[str], redis_client.keys("org:*:theme")))
    assert len(keys) == 2
    assert keys[0] != keys[1]
    assert any(str(ORG_A) in k for k in keys)
    assert any(str(ORG_B) in k for k in keys)


def test_delete_only_affects_the_deleting_organizations_key(redis_client: redis_lib.Redis) -> None:
    cache_a = _cache(redis_client, ORG_A)
    cache_b = _cache(redis_client, ORG_B)
    cache_a.set("theme", value="dark")
    cache_b.set("theme", value="light")

    cache_a.delete("theme")

    assert cache_a.exists("theme") is False
    assert cache_b.get("theme") == "light"


def test_queue_push_pop_is_isolated_across_organizations(redis_client: redis_lib.Redis) -> None:
    queue_a = _queue(redis_client, ORG_A)
    queue_b = _queue(redis_client, ORG_B)

    queue_a.push("pending", value="job-a-1")
    queue_b.push("pending", value="job-b-1")

    assert queue_a.length("pending") == 1
    assert queue_b.length("pending") == 1
    assert queue_a.pop("pending") == "job-a-1"
    assert queue_b.pop("pending") == "job-b-1"
    assert queue_a.pop("pending") is None
