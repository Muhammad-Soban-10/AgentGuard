"""Object storage abstraction (AG-T009).

Wraps an S3-compatible client (MinIO locally, S3-compatible in production,
per ADR-0004) so every object key for organization-owned data is built
through `OrganizationScope.object_path(...)` - organization-prefixed by
construction, never ad hoc. Raw evidence/report/export content is never
inlined into a database row (ADR-0004); Postgres rows reference these
objects by path + SHA-256 hash instead (`sha256_hex` below).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import boto3
from botocore.client import BaseClient
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from app.core.config import settings
from app.core.org_scope import OrganizationScope


def get_object_store_client() -> BaseClient:
    """Build an S3-compatible client from `settings.object_store_*`. Path-
    style addressing is required for MinIO (virtual-hosted-style addressing
    needs DNS matching the bucket name, which a local endpoint doesn't have)."""
    return boto3.client(
        "s3",
        endpoint_url=settings.object_store_endpoint,
        aws_access_key_id=settings.object_store_access_key,
        aws_secret_access_key=settings.object_store_secret_key,
        config=BotoConfig(s3={"addressing_style": "path"}),
    )


def sha256_hex(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _expired_evidence(key: str, modified: datetime) -> bool:
    return key.split("/")[1:2] == ["evidence"] and (
        modified + timedelta(days=settings.evidence_retention_days) <= datetime.now(UTC)
    )


class OrganizationObjectStore:
    """Organization-scoped object storage operations against one bucket.
    Every object key is built through `scope.object_path(...)`, so a
    cross-organization key collision is structurally impossible."""

    def __init__(
        self, client: BaseClient, scope: OrganizationScope, bucket: str | None = None
    ) -> None:
        self._client = client
        self._scope = scope
        self._bucket = bucket if bucket is not None else settings.object_store_bucket

    def put(self, *parts: str, body: bytes) -> tuple[str, str]:
        """Upload `body` and return its `(object_key, sha256_hex)` - a
        Postgres row referencing this object stores both (ADR-0004), never
        the raw content."""
        key = self._scope.object_path(*parts)
        self._client.put_object(Bucket=self._bucket, Key=key, Body=body)
        return key, sha256_hex(body)

    def get(self, *parts: str) -> bytes:
        key = self._scope.object_path(*parts)
        response = self._client.get_object(Bucket=self._bucket, Key=key)
        if _expired_evidence(key, response["LastModified"]):
            response["Body"].close()
            raise FileNotFoundError("Evidence retention period elapsed")
        body: bytes = response["Body"].read()
        return body

    def exists(self, *parts: str) -> bool:
        key = self._scope.object_path(*parts)
        try:
            metadata = self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey"}:
                return False
            raise
        return not _expired_evidence(key, metadata["LastModified"])

    def delete(self, *parts: str) -> None:
        key = self._scope.object_path(*parts)
        self._client.delete_object(Bucket=self._bucket, Key=key)

    def list_keys(self, *prefix_parts: str) -> list[str]:
        """List keys under this organization's prefix. `prefix_parts` is
        required (at least one part, e.g. a category like "evidence") so
        listing always goes through `OrganizationScope.object_path` rather
        than a hand-built prefix string that could bypass scoping."""
        prefix = self._scope.object_path(*prefix_parts)
        paginator = self._client.get_paginator("list_objects_v2")
        keys: list[str] = []
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                if not _expired_evidence(obj["Key"], obj["LastModified"]):
                    keys.append(obj["Key"])
        return keys
