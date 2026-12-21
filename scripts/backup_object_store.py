#!/usr/bin/env python3
"""AG-T092: object-store backup - downloads every object in a bucket to a
local directory, preserving each object's full key as its relative path,
plus a `manifest.json` recording every object's key and SHA-256 hash (the
same hash function `app.core.object_storage.sha256_hex` uses for content
integrity elsewhere in this codebase) so a restore can be verified
byte-for-byte, not just "some file exists at this path."

Operates at the whole-bucket level (every organization's objects, via
`OrganizationScope.object_path(...)`-prefixed keys) rather than one
organization's `OrganizationObjectStore` - a disaster-recovery backup tool
backs up the whole store, not one tenant's slice of it.

Usage: python scripts/backup_object_store.py <output-dir>
  Reads connection info from OBJECT_STORE_ENDPOINT/OBJECT_STORE_ACCESS_KEY/
  OBJECT_STORE_SECRET_KEY/OBJECT_STORE_BUCKET (the same settings
  `backend/app/core/object_storage.py` reads), defaulting to the same
  local values docker-compose.yml's minio service uses.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import boto3
from botocore.client import BaseClient
from botocore.config import Config as BotoConfig


def _client() -> BaseClient:
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("OBJECT_STORE_ENDPOINT", "http://localhost:9000"),
        aws_access_key_id=os.environ.get("OBJECT_STORE_ACCESS_KEY", "change-me"),
        aws_secret_access_key=os.environ.get("OBJECT_STORE_SECRET_KEY", "change-me-now"),
        config=BotoConfig(s3={"addressing_style": "path"}),
    )


def backup(output_dir: Path, bucket: str) -> dict[str, object]:
    client = _client()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, str]] = []

    paginator = client.get_paginator("list_objects_v2")
    object_count = 0
    total_bytes = 0
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            response = client.get_object(Bucket=bucket, Key=key)
            body = response["Body"].read()
            digest = hashlib.sha256(body).hexdigest()

            dest = output_dir / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)

            manifest.append({"key": key, "sha256": digest, "bytes": str(len(body))})
            object_count += 1
            total_bytes += len(body)

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps({"bucket": bucket, "objects": manifest}, indent=2))

    summary = {"bucket": bucket, "object_count": object_count, "total_bytes": total_bytes}
    print(
        f"Backed up {object_count} objects ({total_bytes} bytes) from bucket "
        f"'{bucket}' -> {output_dir}"
    )
    return summary


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: backup_object_store.py <output-dir>", file=sys.stderr)
        return 2
    output_dir = Path(sys.argv[1])
    bucket = os.environ.get("OBJECT_STORE_BUCKET", "agentguard-evidence")
    backup(output_dir, bucket)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
