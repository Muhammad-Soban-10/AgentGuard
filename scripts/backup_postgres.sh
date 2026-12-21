#!/usr/bin/env sh
# AG-T092: PostgreSQL backup. Uses `pg_dump`'s custom format (-Fc) -
# compressed, supports selective/parallel restore via pg_restore, the
# standard choice for a real restorable backup (a plain SQL dump only
# supports full serial replay).
#
# Usage: scripts/backup_postgres.sh [output-path]
#   Reads connection info from PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE
#   (standard libpq env vars pg_dump already understands), defaulting to
#   the same local values docker-compose.yml's postgres service uses.
#   Defaults output-path to backups/agentguard-<UTC timestamp>.dump.
set -eu

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-agentguard}"
PGDATABASE="${PGDATABASE:-agentguard}"
export PGHOST PGPORT PGUSER PGDATABASE
export PGPASSWORD="${PGPASSWORD:-agentguard}"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUTPUT="${1:-backups/agentguard-${TIMESTAMP}.dump}"
mkdir -p "$(dirname "$OUTPUT")"

echo "Backing up ${PGUSER}@${PGHOST}:${PGPORT}/${PGDATABASE} -> ${OUTPUT}"
pg_dump -Fc --no-owner --no-privileges -f "$OUTPUT"

SIZE=$(wc -c < "$OUTPUT" | tr -d ' ')
echo "Backup complete: ${OUTPUT} (${SIZE} bytes)"
