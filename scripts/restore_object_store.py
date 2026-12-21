#!/usr/bin/env python3
"""AG-T092: object-store restore, the counterpart to backup_object_store.py.
Re-uploads every object recorded in a backup directory's `manifest.json`
and verifies each restored object's SHA-256 hash matches the manifest
before declaring success - "the file exists" is not proof it restored
correctly; a hash match is.

Usage: python scripts/restore_object_store.py <backup-dir>
  Same OBJECT_STORE_* environment variables as backup_object_store.py.
  Creates the target bucket if it does not already exist (a real disaster-
  recovery restore usually targets a fresh store).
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
from botocore.exceptions import ClientError


def _client() -> BaseClient:
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("OBJECT_STORE_ENDPOINT", "http://localhost:9000"),
        aws_access_key_id=os.environ.get("OBJECT_STORE_ACCESS_KEY", "change-me"),
        aws_secret_access_key=os.environ.get("OBJECT_STORE_SECRET_KEY", "change-me-now"),
        config=BotoConfig(s3={"addressing_style": "path"}),
    )


def _ensure_bucket(client: BaseClient, bucket: str) -> None:
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError:
        client.create_bucket(Bucket=bucket)


def restore(backup_dir: Path, bucket: str) -> dict[str, object]:
    client = _client()
    manifest = json.loads((backup_dir / "manifest.json").read_text())
    _ensure_bucket(client, bucket)

    restored = 0
    verified = 0
    mismatches: list[str] = []
    for entry in manifest["objects"]:
        key = entry["key"]
        expected_hash = entry["sha256"]
        body = (backup_dir / key).read_bytes()

        actual_hash_on_disk = hashlib.sha256(body).hexdigest()
        if actual_hash_on_disk != expected_hash:
            mismatches.append(f"{key}: backup file on disk does not match its own manifest hash")
            continue

        client.put_object(Bucket=bucket, Key=key, Body=body)
        restored += 1

        # Verify what actually landed in the store, not just what was sent -
        # re-fetches the object and re-hashes the round-tripped bytes.
        response = client.get_object(Bucket=bucket, Key=key)
        restored_body = response["Body"].read()
        restored_hash = hashlib.sha256(restored_body).hexdigest()
        if restored_hash != expected_hash:
            mismatches.append(
                f"{key}: restored object hash does not match manifest "
                f"({restored_hash} != {expected_hash})"
            )
            continue
        verified += 1

    print(
        f"Restored {restored}/{len(manifest['objects'])} objects into bucket '{bucket}'; "
        f"{verified} verified byte-for-byte via SHA-256"
    )
    if mismatches:
        print(f"{len(mismatches)} MISMATCH(ES):")
        for m in mismatches:
            print(f"  - {m}")

    return {
        "bucket": bucket,
        "restored": restored,
        "verified": verified,
        "total": len(manifest["objects"]),
        "mismatches": mismatches,
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: restore_object_store.py <backup-dir>", file=sys.stderr)
        return 2
    backup_dir = Path(sys.argv[1])
    bucket = os.environ.get("OBJECT_STORE_BUCKET", "agentguard-evidence")
    result = restore(backup_dir, bucket)
    return 1 if result["mismatches"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
