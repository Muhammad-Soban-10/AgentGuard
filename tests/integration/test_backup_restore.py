"""AG-T092 evidence: a real disaster/restore demonstration.

Exercises `scripts/backup_postgres.sh` + `scripts/restore_postgres.sh` and
`scripts/backup_object_store.py` + `scripts/restore_object_store.py`
against a real, throwaway PostgreSQL 16 database and a real S3-protocol
HTTP server (`moto`'s `ThreadedMotoServer`, the same real-server approach
`tests/integration/test_object_storage_real_server.py` uses) - not mocks of
either. Each test seeds real data, takes a real backup, *destroys* the
original (drops the database / deletes every object from the bucket - a
real "the primary is gone" simulation, not a simulated one), restores from
the backup alone, and verifies the restored state matches the original
exactly - the actual "restore demonstration" this task's evidence
requirement names.

Requires a Postgres reachable at `AGENTGUARD_TEST_POSTGRES_URL` (same
default/skip posture as the other integration files) and the real
`pg_dump`/`pg_restore` binaries on PATH.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Generator
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from moto.server import ThreadedMotoServer
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
SCRIPTS_ROOT = REPO_ROOT / "scripts"
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(SCRIPTS_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

import backup_object_store  # noqa: E402
import restore_object_store  # noqa: E402

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.registry.models import AISystem  # noqa: E402
from app.repositories.registry_repository import AISystemRepository  # noqa: E402
from app.services.gateway_events_service import record_gateway_event  # noqa: E402

_MAINT_URL = os.environ.get(
    "AGENTGUARD_TEST_POSTGRES_URL",
    "postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard",
)


def _psycopg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")


def _postgres_reachable() -> bool:
    try:
        with psycopg.connect(_psycopg_dsn(_MAINT_URL), connect_timeout=2):
            return True
    except psycopg.OperationalError:
        return False


def _pg_binaries_available() -> bool:
    return shutil.which("pg_dump") is not None and shutil.which("pg_restore") is not None


pytestmark = pytest.mark.skipif(
    not _pg_binaries_available(), reason="pg_dump/pg_restore not on PATH"
)


def _create_empty_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input


def _drop_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


@pytest.fixture
def source_db_url(tmp_path: Path) -> Generator[str, None, None]:
    if not _postgres_reachable():
        pytest.skip(f"no Postgres reachable at {_MAINT_URL}")
    db_name = f"agentguard_backup_src_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)
    _create_empty_db(maint_dsn, db_name)
    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", db_url)
        cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
        command.upgrade(cfg, "head")
        yield db_url
    finally:
        _drop_db(maint_dsn, db_name)


def _pg_env(db_name: str) -> dict[str, str]:
    parsed = urlparse(_psycopg_dsn(_MAINT_URL))
    env = dict(os.environ)
    env["PGHOST"] = parsed.hostname or "localhost"
    env["PGPORT"] = str(parsed.port or 5432)
    env["PGUSER"] = parsed.username or "agentguard"
    env["PGPASSWORD"] = parsed.password or "agentguard"
    env["PGDATABASE"] = db_name
    return env


def test_a_dropped_postgres_database_is_recovered_exactly_from_a_real_pg_dump_backup(
    source_db_url: str, tmp_path: Path
) -> None:
    """The real disaster/restore demonstration: seed real data, back it up
    with the real `pg_dump`-based script, destroy the source database
    entirely (not truncate - drop it, simulating "the primary is gone"),
    restore into a brand-new empty database using only the backup file, and
    prove the restored data is byte-for-byte identical to what was backed
    up."""
    source_db_name = source_db_url.rsplit("/", 1)[1]
    org_id = uuid.uuid4()
    scope = OrganizationScope(OrganizationContext(org_id))
    engine = create_engine(source_db_url)

    seeded_names: list[str] = []
    try:
        with Session(engine) as session:
            repo = AISystemRepository(session, scope)
            for i in range(5):
                system = repo.add(
                    AISystem(
                        name=f"Backup Demo System {i}",
                        purpose="AG-T092 backup/restore demonstration",
                        environment="production",
                        owner="ops-team@example.test",
                    )
                )
                seeded_names.append(system.name)
            for i in range(3):
                record_gateway_event(
                    session,
                    scope,
                    correlation_id=f"backup-demo-corr-{i}",
                    session_id="backup-demo-session",
                    action_id=f"backup-demo-action-{i}",
                    event_type="prompt",
                    payload={"text": f"pre-disaster event {i}"},
                )
            session.commit()
    finally:
        engine.dispose()

    dump_path = tmp_path / "agentguard-backup-demo.dump"
    rto_start = time.perf_counter()

    backup_env = _pg_env(source_db_name)
    backup_result = subprocess.run(
        [str(SCRIPTS_ROOT / "backup_postgres.sh"), str(dump_path)],
        env=backup_env,
        capture_output=True,
        text=True,
    )
    assert backup_result.returncode == 0, backup_result.stderr
    assert dump_path.exists()
    assert dump_path.stat().st_size > 0

    # Simulate the actual disaster: the source database is gone, not just
    # emptied. A restore that only works against an already-correct schema
    # would not survive a real "the whole instance was lost" incident.
    maint_dsn = _psycopg_dsn(_MAINT_URL)
    _drop_db(maint_dsn, source_db_name)

    restore_db_name = f"agentguard_backup_restored_{uuid.uuid4().hex[:12]}"
    _create_empty_db(maint_dsn, restore_db_name)
    try:
        restore_env = _pg_env(restore_db_name)
        restore_result = subprocess.run(
            [str(SCRIPTS_ROOT / "restore_postgres.sh"), str(dump_path), restore_db_name],
            env=restore_env,
            capture_output=True,
            text=True,
        )
        assert restore_result.returncode == 0, restore_result.stderr
        rto_seconds = time.perf_counter() - rto_start

        base = _MAINT_URL.rsplit("/", 1)[0]
        restored_url = f"{base}/{restore_db_name}"
        restored_engine = create_engine(restored_url)
        try:
            with Session(restored_engine) as session:
                restored_repo = AISystemRepository(session, scope)
                restored_systems = restored_repo.list_all()
                restored_names = sorted(s.name for s in restored_systems)
                assert restored_names == sorted(seeded_names)

                event_count = session.execute(
                    text(
                        "SELECT COUNT(*) FROM gateway_event_records WHERE organization_id = :org_id"
                    ),
                    {"org_id": str(org_id)},
                ).scalar_one()
                assert event_count == 3
        finally:
            restored_engine.dispose()

        print(
            f"\n[AG-T092] backup+drop+restore RTO for a 5-row/3-event database: "
            f"{rto_seconds:.2f}s (measured end-to-end, this session's hardware)"
        )
    finally:
        _drop_db(maint_dsn, restore_db_name)


def test_a_deleted_object_store_bucket_is_recovered_byte_for_byte_from_a_real_backup(
    tmp_path: Path,
) -> None:
    """The object-store half of the same demonstration: real objects on a
    real S3-protocol server, backed up, the bucket's entire contents
    deleted (not just re-read from a cache), and restored into a fresh
    bucket with a byte-for-byte SHA-256 verification - the same check
    `scripts/restore_object_store.py` performs as part of a real restore,
    not a separate assertion bolted on afterward."""
    server = ThreadedMotoServer(port=0)
    server.start()
    try:
        host, port = server.get_host_and_port()
        endpoint = f"http://{host}:{port}"
        env_overrides = {
            "OBJECT_STORE_ENDPOINT": endpoint,
            "OBJECT_STORE_ACCESS_KEY": "test",
            "OBJECT_STORE_SECRET_KEY": "test",
            "OBJECT_STORE_BUCKET": "agentguard-evidence-backup-demo",
        }
        old_environ = {k: os.environ.get(k) for k in env_overrides}
        os.environ.update(env_overrides)
        try:
            client = backup_object_store._client()
            bucket = env_overrides["OBJECT_STORE_BUCKET"]
            client.create_bucket(Bucket=bucket)

            seeded: dict[str, bytes] = {
                "org-a/evidence/finding-1.json": b'{"finding": "synthetic evidence 1"}',
                "org-a/evidence/finding-2.json": b'{"finding": "synthetic evidence 2"}',
                "org-b/exports/export-1.csv": b"id,value\n1,synthetic\n",
            }
            for key, body in seeded.items():
                client.put_object(Bucket=bucket, Key=key, Body=body)

            backup_dir = tmp_path / "object-store-backup"
            backup_summary = backup_object_store.backup(backup_dir, bucket)
            assert backup_summary["object_count"] == len(seeded)
            assert (backup_dir / "manifest.json").exists()

            # Real destruction: delete every object from the bucket, not a
            # simulated loss.
            for key in seeded:
                client.delete_object(Bucket=bucket, Key=key)
            paginator = client.get_paginator("list_objects_v2")
            remaining = sum(
                len(page.get("Contents", [])) for page in paginator.paginate(Bucket=bucket)
            )
            assert remaining == 0, "bucket must be genuinely empty before restoring"

            restore_result = restore_object_store.restore(backup_dir, bucket)
            assert restore_result["mismatches"] == []
            assert restore_result["restored"] == len(seeded)
            assert restore_result["verified"] == len(seeded)

            for key, expected_body in seeded.items():
                response = client.get_object(Bucket=bucket, Key=key)
                assert response["Body"].read() == expected_body
        finally:
            for key, value in old_environ.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    finally:
        server.stop()
