#!/usr/bin/env sh
# AG-T092: PostgreSQL restore, the counterpart to backup_postgres.sh.
#
# Usage: scripts/restore_postgres.sh <dump-path> [target-database]
#   Restores into target-database (default: PGDATABASE or "agentguard"),
#   which must already exist and be empty (or at least not contain
#   conflicting objects) - this script does not create or drop databases
#   itself, since doing that safely (terminating other backends, etc.)
#   is the caller's/orchestrator's responsibility, not a backup tool's.
#   --clean --if-exists lets pg_restore drop pre-existing objects inside
#   the target database before recreating them, so restoring into a
#   database that already has the (now-stale) schema in it still works.
set -eu

if [ $# -lt 1 ]; then
  echo "usage: $0 <dump-path> [target-database]" >&2
  exit 2
fi
DUMP_PATH="$1"
if [ ! -f "$DUMP_PATH" ]; then
  echo "dump file not found: ${DUMP_PATH}" >&2
  exit 2
fi

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-agentguard}"
PGDATABASE="${2:-${PGDATABASE:-agentguard}}"
export PGHOST PGPORT PGUSER PGDATABASE
export PGPASSWORD="${PGPASSWORD:-agentguard}"

echo "Restoring ${DUMP_PATH} -> ${PGUSER}@${PGHOST}:${PGPORT}/${PGDATABASE}"
pg_restore --clean --if-exists --no-owner --no-privileges -d "$PGDATABASE" "$DUMP_PATH"

echo "Restore complete into database: ${PGDATABASE}"
