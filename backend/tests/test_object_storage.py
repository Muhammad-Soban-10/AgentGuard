"""AG-T009 evidence: isolation tests for object storage paths (S3/MinIO).

Runs against a real boto3 S3 client backed by `moto`'s in-process mock AWS
server (see `s3_client`/`s3_bucket` in conftest.py), exercising the actual
S3 API surface rather than a hand-rolled stand-in.
"""

from __future__ import annotations

import uuid

from botocore.client import BaseClient

from app.core.object_storage import OrganizationObjectStore, get_object_store_client, sha256_hex
from app.core.org_scope import OrganizationContext, OrganizationScope

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()


def _store(client: BaseClient, org: uuid.UUID, bucket: str) -> OrganizationObjectStore:
    return OrganizationObjectStore(
        client, OrganizationScope(OrganizationContext(org)), bucket=bucket
    )


def test_get_object_store_client_builds_without_connecting() -> None:
    client = get_object_store_client()
    assert client is not None


def test_put_and_get_round_trips_within_one_organization(
    s3_client: BaseClient, s3_bucket: str
) -> None:
    store = _store(s3_client, ORG_A, s3_bucket)
    body = b'{"ok": true}'

    key, digest = store.put("evidence", "e1.json", body=body)

    assert store.get("evidence", "e1.json") == body
    assert digest == sha256_hex(body)
    assert key.startswith(f"{ORG_A}/")


def test_exists_is_false_for_a_never_written_key(s3_client: BaseClient, s3_bucket: str) -> None:
    assert _store(s3_client, ORG_A, s3_bucket).exists("evidence", "missing.json") is False


def test_same_object_path_is_isolated_across_organizations(
    s3_client: BaseClient, s3_bucket: str
) -> None:
    store_a = _store(s3_client, ORG_A, s3_bucket)
    store_b = _store(s3_client, ORG_B, s3_bucket)

    store_a.put("evidence", "e1.json", body=b"org-a-content")

    # Org B never sees org A's object under the identical logical path.
    assert store_b.exists("evidence", "e1.json") is False

    store_b.put("evidence", "e1.json", body=b"org-b-content")
    assert store_a.get("evidence", "e1.json") == b"org-a-content"
    assert store_b.get("evidence", "e1.json") == b"org-b-content"


def test_list_keys_only_returns_the_scoped_organizations_objects(
    s3_client: BaseClient, s3_bucket: str
) -> None:
    store_a = _store(s3_client, ORG_A, s3_bucket)
    store_b = _store(s3_client, ORG_B, s3_bucket)
    store_a.put("evidence", "e1.json", body=b"1")
    store_a.put("evidence", "e2.json", body=b"2")
    store_b.put("evidence", "e1.json", body=b"3")

    keys_a = store_a.list_keys("evidence")
    keys_b = store_b.list_keys("evidence")

    assert len(keys_a) == 2
    assert all(k.startswith(f"{ORG_A}/") for k in keys_a)
    assert len(keys_b) == 1
    assert all(k.startswith(f"{ORG_B}/") for k in keys_b)


def test_delete_only_affects_the_deleting_organizations_object(
    s3_client: BaseClient, s3_bucket: str
) -> None:
    store_a = _store(s3_client, ORG_A, s3_bucket)
    store_b = _store(s3_client, ORG_B, s3_bucket)
    store_a.put("evidence", "e1.json", body=b"a")
    store_b.put("evidence", "e1.json", body=b"b")

    store_a.delete("evidence", "e1.json")

    assert store_a.exists("evidence", "e1.json") is False
    assert store_b.get("evidence", "e1.json") == b"b"
