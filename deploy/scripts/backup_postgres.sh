#!/usr/bin/env bash
# Non-destructive PostgreSQL logical backup script for Boomerang.
# Requires DATABASE_URL (or PGHOST/PGUSER/PGDATABASE/PGPASSWORD) and BACKUP_DIR.
# Retention pruning is DISABLED unless BACKUP_RETENTION_DAYS is explicitly set
# by the operator after approving backup retention policy.

set -euo pipefail

if [[ -z "${BACKUP_DIR:-}" ]]; then
  echo "ERROR: BACKUP_DIR must be set." >&2
  exit 1
fi

if [[ -z "${DATABASE_URL:-}" && -z "${PGHOST:-}" ]]; then
  echo "ERROR: Set DATABASE_URL or standard PG* connection variables." >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/boomerang_${TIMESTAMP}.dump"
SHA_FILE="${OUT_FILE}.sha256"

echo "Starting pg_dump backup to ${OUT_FILE}..."
if [[ -n "${DATABASE_URL:-}" ]]; then
  pg_dump --format=custom --no-owner --no-privileges --dbname="${DATABASE_URL}" --file="${OUT_FILE}"
else
  pg_dump --format=custom --no-owner --no-privileges --file="${OUT_FILE}"
fi

sha256sum "${OUT_FILE}" > "${SHA_FILE}"
echo "Backup written and checksummed: ${OUT_FILE}"

if [[ -n "${BACKUP_RETENTION_DAYS:-}" ]]; then
  echo "Pruning backups older than operator-configured ${BACKUP_RETENTION_DAYS} days..."
  find "${BACKUP_DIR}" -maxdepth 1 -name 'boomerang_*.dump*' -mtime +"${BACKUP_RETENTION_DAYS}" -delete
else
  echo "INFO: BACKUP_RETENTION_DAYS not set; skipping automatic deletion."
fi
