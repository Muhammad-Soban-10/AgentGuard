"""AG-T084 evidence: `app.core.object_storage` (AG-T009) against a real
S3-protocol HTTP server, not `mock_aws` (`backend/tests/test_object_storage.
py`'s `s3_client` fixture, `backend/tests/conftest.py`).

`mock_aws` is a decorator that patches botocore's request layer in-process -
`get_object_store_client()`'s boto3 client never actually opens a socket
under it, so a real wire-format bug (signing, path-style addressing,
pagination framing, an error response botocore can't parse) would pass
that suite for the wrong reason. `moto[server]`'s `ThreadedMotoServer`
instead runs the same moto S3 implementation as a real, separate HTTP
server on `127.0.0.1` that `get_object_store_client()`'s real boto3 client
talks to over genuine TCP/HTTP, the same way it talks to real MinIO in dev
(`docker-compose.yml`'s `minio` service) or S3 in production (ADR-0004) -
closing that gap without needing a reachable `dl.min.io` (blocked by this
environment's egress allowlist) or a Docker daemon (unavailable in this
sandbox; `docker compose up -d minio` remains the equivalent real-MinIO run
for an environment that has both).
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from botocore.client import BaseClient
from moto.server import ThreadedMotoServer

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.core.object_storage import (  # noqa: E402
    OrganizationObjectStore,
    get_object_store_client,
    sha256_hex,
)
from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()
BUCKET = "agentguard-evidence-real-server-test"


@pytest.fixture(scope="module")
def real_s3_server() -> Generator[str, None, None]:
    """A real, separate HTTP process (well, thread) implementing the S3
    API - started once per module since it takes real wall-clock time to
    bind a socket, the same session/module-scoped-server-fixture posture
    `backend/tests/conftest.py`'s `redis_client`'s underlying server takes."""
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    endpoint = f"http://{host}:{port}"
    try:
        yield endpoint
    finally:
        server.stop()


@pytest.fixture
def real_object_store_client(real_s3_server: str, monkeypatch: pytest.MonkeyPatch) -> BaseClient:
    """Points AgentGuard's own `get_object_store_client()` - the actual
    production factory function, not a hand-built boto3 client - at the
    real local server via the same `settings.object_store_*` fields it
    reads in dev/prod. boto3 falls back to `us-east-1` when no region is
    configured, so no extra region setting is needed here either."""
    monkeypatch.setattr(settings, "object_store_endpoint", real_s3_server)
    monkeypatch.setattr(settings, "object_store_access_key", "test")
    monkeypatch.setattr(settings, "object_store_secret_key", "test")
    return get_object_store_client()


@pytest.fixture
def real_bucket(real_object_store_client: BaseClient) -> str:
    real_object_store_client.create_bucket(Bucket=BUCKET)
    return BUCKET


def _store(client: BaseClient, org: uuid.UUID) -> OrganizationObjectStore:
    return OrganizationObjectStore(
        client, OrganizationScope(OrganizationContext(org)), bucket=BUCKET
    )


def test_get_object_store_client_talks_to_the_real_local_server(
    real_object_store_client: BaseClient, real_bucket: str
) -> None:
    """Smoke test that the client `get_object_store_client()` itself builds
    (path-style addressing, the configured endpoint) can complete a real
    request/response round trip - not just that a hand-built client can."""
    response = real_object_store_client.list_buckets()
    assert any(b["Name"] == real_bucket for b in response["Buckets"])


def test_put_and_get_round_trips_over_a_real_http_connection(
    real_object_store_client: BaseClient, real_bucket: str
) -> None:
    store = _store(real_object_store_client, ORG_A)
    body = b'{"finding": "real wire round trip"}'

    key, digest = store.put("evidence", "e1.json", body=body)

    assert store.get("evidence", "e1.json") == body
    assert digest == sha256_hex(body)
    assert key.startswith(f"{ORG_A}/")


def test_same_object_path_is_isolated_across_organizations_over_real_http(
    real_object_store_client: BaseClient, real_bucket: str
) -> None:
    store_a = _store(real_object_store_client, ORG_A)
    store_b = _store(real_object_store_client, ORG_B)

    store_a.put("evidence", "e1.json", body=b"org-a-content")

    assert store_b.exists("evidence", "e1.json") is False

    store_b.put("evidence", "e1.json", body=b"org-b-content")
    assert store_a.get("evidence", "e1.json") == b"org-a-content"
    assert store_b.get("evidence", "e1.json") == b"org-b-content"


def test_list_keys_pages_through_a_real_list_objects_v2_response(
    real_object_store_client: BaseClient, real_bucket: str
) -> None:
    """Exercises the real paginator against a real server response, unlike
    the `mock_aws` suite's single-page listings - the wire-format detail
    `mock_aws` cannot fail on since it never serializes a real response."""
    store = _store(real_object_store_client, ORG_A)
    for i in range(5):
        store.put("evidence", f"e{i}.json", body=f"{i}".encode())

    keys = store.list_keys("evidence")

    assert len(keys) == 5
    assert all(k.startswith(f"{ORG_A}/evidence/") for k in keys)


def test_delete_only_affects_the_deleting_organizations_object_over_real_http(
    real_object_store_client: BaseClient, real_bucket: str
) -> None:
    store_a = _store(real_object_store_client, ORG_A)
    store_b = _store(real_object_store_client, ORG_B)
    store_a.put("evidence", "e1.json", body=b"a")
    store_b.put("evidence", "e1.json", body=b"b")

    store_a.delete("evidence", "e1.json")

    assert store_a.exists("evidence", "e1.json") is False
    assert store_b.get("evidence", "e1.json") == b"b"
