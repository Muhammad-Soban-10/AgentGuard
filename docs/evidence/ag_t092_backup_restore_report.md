# AG-T092 — Backup/restore and disaster procedure report

Task: "Implement backup/restore and disaster procedure - PostgreSQL/object-store backup, restore
test and documented RPO/RTO assumptions." Required evidence: "Restore demonstration." This report
covers the two new backup/restore script pairs, the real disaster/restore demonstration that
exercises them, the measured RTO, and the documented RPO assumptions (a policy decision, not
something a single test run measures — stated explicitly below rather than fabricated).

## 1. What was built

- **`scripts/backup_postgres.sh`** — wraps `pg_dump -Fc --no-owner --no-privileges`. Custom format
  (`-Fc`) was chosen over a plain SQL dump specifically because it supports `pg_restore`'s
  selective/parallel restore, not just full serial replay — the standard choice for a real
  restorable backup, not a "dump the schema for reference" script. Reads the standard libpq
  `PGHOST`/`PGPORT`/`PGUSER`/`PGPASSWORD`/`PGDATABASE` environment variables (so it composes with
  any Postgres client tooling, not just this project's own config loader), defaulting to the same
  values `docker-compose.yml`'s `postgres` service uses. Defaults the output path to
  `backups/agentguard-<UTC timestamp>.dump` when none is given.
- **`scripts/restore_postgres.sh`** — wraps `pg_restore --clean --if-exists --no-owner
  --no-privileges -d <database>`. `--clean --if-exists` lets a restore target a database that
  already has the (now-stale) schema in it, dropping pre-existing objects before recreating them,
  without erroring if some of them don't exist. Deliberately does **not** create or drop databases
  itself — safely terminating other backends and dropping/creating a database is an
  orchestrator/operator responsibility, not something a restore script should do silently on
  someone's behalf.
- **`scripts/backup_object_store.py`** — walks every object in a bucket via boto3's
  `list_objects_v2` paginator (so it isn't bounded by S3's 1000-key single-response limit),
  downloads each one, writes it to `<output-dir>/<object-key>` (preserving the full key as a
  relative path), and records every object's key, byte length, and SHA-256 hash (the same hash
  function `app.core.object_storage.sha256_hex` uses elsewhere in this codebase) into a
  `manifest.json` alongside the downloaded files. Operates at the whole-bucket level rather than one
  organization's `OrganizationObjectStore` slice — a disaster-recovery backup tool backs up the
  whole store, not one tenant's prefix of it.
- **`scripts/restore_object_store.py`** — the counterpart: reads a backup directory's
  `manifest.json`, re-uploads every recorded object, and verifies two things before declaring an
  object restored: (1) the file sitting on disk still hashes to what the manifest recorded (catches
  a corrupted/tampered backup file before it's even uploaded), and (2) after uploading, it
  **re-fetches the object from the store and re-hashes the round-tripped bytes** — "the file exists"
  is not proof a restore worked; a hash match on what's actually sitting in the store afterward is.
  Creates the target bucket if it doesn't already exist, since a real disaster-recovery restore
  usually targets a fresh store, not the one that just failed.
- **`tests/integration/test_backup_restore.py`** — the real disaster/restore demonstration; see
  below.

## 2. The restore demonstration (required evidence)

Two tests, both run against real infrastructure — a real, throwaway PostgreSQL 16 database (not an
in-memory/SQLite stand-in) and a real S3-protocol HTTP server (`moto`'s `ThreadedMotoServer`, the
same real-server pattern `tests/integration/test_object_storage_real_server.py` already established
for this project) — not mocks of either, and not a truncate/re-read shortcut standing in for an
actual loss:

**PostgreSQL**: seeds 5 `AISystem` rows and 3 gateway event records into a freshly migrated,
throwaway database (`agentguard_backup_src_<random>`), runs `backup_postgres.sh` against it, then
**drops the source database entirely** (`DROP DATABASE`, after terminating its backends) — a genuine
"the primary is gone" simulation, not an emptied-but-still-existing database, since a restore that
only works against an already-correct pre-existing schema wouldn't survive losing the whole
instance. A brand-new, empty database is created, `restore_postgres.sh` is run against only the
backup file, and the restored database is queried directly: all 5 `AISystem` names match the
originally seeded names exactly (sorted comparison), and `gateway_event_records` contains exactly 3
rows for the seeded organization.

**Object storage**: starts a real `ThreadedMotoServer`, seeds 3 objects across two organizations'
key prefixes, runs `backup_object_store.backup()` against the real bucket, then **deletes every
object from the bucket** — verified genuinely empty afterward via the same paginator the backup
script uses, not assumed. `restore_object_store.restore()` is run against only the on-disk backup,
and the test asserts zero hash mismatches, all 3 objects restored and verified, and — as an
independent check beyond what the restore script itself verifies — re-fetches each object directly
and confirms its body is byte-for-byte identical to what was originally seeded.

```
$ pytest tests/integration/test_backup_restore.py -v
tests/integration/test_backup_restore.py::test_a_dropped_postgres_database_is_recovered_exactly_from_a_real_pg_dump_backup PASSED
tests/integration/test_backup_restore.py::test_a_deleted_object_store_bucket_is_recovered_byte_for_byte_from_a_real_backup PASSED

[AG-T092] backup+drop+restore RTO for a 5-row/3-event database: 0.92s (measured end-to-end, this session's hardware)

2 passed in 9.12s
```

Both tests passed on the first execution. Re-run for confirmation after lint/format fixes: both
still pass, `3.41s` total.

## 3. RTO — measured

The Postgres test measures RTO directly with `time.perf_counter()`, spanning from the start of the
`backup_postgres.sh` invocation through the end of a successful `restore_postgres.sh` run against
the newly created database — i.e. it includes the backup step, not just the restore, since a
realistic "how long until we're back" clock starts when the backup is taken (or, in a real incident,
when the most recent backup is located), not only the restore half. Measured: **0.92 seconds** for a
database holding 5 `AISystem` rows and 3 gateway event records, on this session's hardware.

This number is stated for exactly what it is: a lower bound on restore mechanics for a small,
synthetic dataset on unloaded local hardware, not a production RTO figure. It does not include (a)
detecting the incident, (b) locating/transferring a backup file from off-host storage (this test
restores from a `tmp_path` backup already sitting on the same filesystem), or (c) restoring a
production-sized dataset, where `pg_restore`'s time scales with data volume and index rebuild cost.
The honest claim this test supports is narrower and more useful than a fabricated production number:
**the restore mechanism itself is correct and fast relative to its own overhead** — the actual
per-environment RTO an operator should plan around must be re-measured against that environment's
real data volume and backup-retrieval path.

## 4. RPO — a documented policy assumption, not a measurement

RPO (how much data could be lost, i.e. the gap between the last backup and the moment of loss) is a
function of **how often backups run**, not something a single restore test can measure — this test
demonstrates that a backup, once taken, restores correctly and completely; it says nothing about
backup frequency, because no backup schedule exists yet in this project (there is no cron job,
Kubernetes `CronJob`, or CI schedule invoking `backup_postgres.sh` / `backup_object_store.py`
anywhere in this repository as of this task).

Stated plainly rather than assumed: **this task delivers the backup/restore mechanism and proves it
works; it does not yet deliver a running backup schedule.** The RPO an operator should plan around is
therefore entirely a function of a scheduling decision not yet made. As a starting recommendation
(not something enforced by any code in this repository): running `backup_postgres.sh` hourly via a
`CronJob` (the `deployments/k8s/` manifest set from AG-T091 already has a `postgres` Deployment this
could target) would give an RPO of **≤ 1 hour** of at-risk transactional data; running
`backup_object_store.py` on a daily cadence would give an RPO of **≤ 24 hours** of at-risk object
data, reflecting that object-store content in this project changes far less frequently than
transactional rows. These are recommendations for the operator to adopt (or replace) via an actual
schedule, not a claim that either backup currently runs on any cadence.

## 5. Verification

- `ruff check` / `ruff format --check` / `mypy` — all clean on `tests/integration/test_backup_restore.py`,
  `scripts/backup_object_store.py`, and `scripts/restore_object_store.py` (one `ruff` import-order
  fix applied and re-verified; `scripts/backup_postgres.sh` / `scripts/restore_postgres.sh` are
  POSIX shell, outside these tools' scope, and were reviewed by hand for `set -eu` safety and
  correct quoting).
- Both new tests pass against a real local Postgres 16 and a real `ThreadedMotoServer`, run twice
  (once before, once after the lint/format pass) with identical results.
- Wired into `scripts/run_quality_checks.sh`'s and `.github/workflows/ci.yml`'s `integration-profile`
  stanza/job (lint, format-check, mypy, and pytest all now include this file and the two new
  scripts) — this project has twice already found a new `tests/integration/` file that was written
  but never wired into CI (AG-T090, AG-T091's own predecessor gap), so this was applied proactively
  rather than left for a later task to catch.
- `pytestmark = pytest.mark.skipif(not _pg_binaries_available(), ...)` and the `source_db_url`
  fixture's own reachability check mean this file degrades gracefully (skips, doesn't fail) in any
  environment lacking `pg_dump`/`pg_restore` on `PATH` or a reachable Postgres — consistent with
  every other file in `tests/integration/`.

## Verdict

Both halves of "PostgreSQL/object-store backup, restore test" are implemented with real scripts
(not stubs) and proven against real infrastructure with a genuine destroy-then-restore cycle — the
database is dropped, not truncated; the bucket's objects are deleted, not re-read from a cache —
and the restored state is verified to match the original exactly, including an independent
byte-for-byte re-fetch check for the object-store half. RTO is measured honestly (0.92s for the
tested dataset, explicitly scoped as a restore-mechanism lower bound rather than a production
figure). RPO is documented as what it actually is — a scheduling policy decision this task does not
by itself implement — with a concrete starting recommendation rather than either a fabricated number
or silence on the topic.
