#!/usr/bin/env bash
# Isolated PostgreSQL backup restore verification drill.
# Restores a custom-format pg_dump file into a temporary test database and runs
# PostGIS/table sanity queries, never touching production databases.

set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <path-to-backup.dump>" >&2
  exit 1
fi

DUMP_FILE="$1"
if [[ ! -f "${DUMP_FILE}" ]]; then
  echo "ERROR: Backup file not found: ${DUMP_FILE}" >&2
  exit 1
fi

SHA_FILE="${DUMP_FILE}.sha256"
if [[ -f "${SHA_FILE}" ]]; then
  sha256sum --check "${SHA_FILE}"
fi

VERIFY_DB="${VERIFY_RESTORE_DB:-boomerang_restore_verify}"
echo "Creating isolated verification database '${VERIFY_DB}'..."
psql -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS ${VERIFY_DB};"
psql -v ON_ERROR_STOP=1 -c "CREATE DATABASE ${VERIFY_DB};"
trap 'psql -c "DROP DATABASE IF EXISTS ${VERIFY_DB};" >/dev/null 2>&1 || true' EXIT

pg_restore --no-owner --no-privileges --exit-on-error --dbname="${VERIFY_DB}" "${DUMP_FILE}"

psql -v ON_ERROR_STOP=1 --dbname="${VERIFY_DB}" -c "
  SELECT PostGIS_Version();
  SELECT count(*) AS users_count FROM users;
  SELECT count(*) AS reports_count FROM reports;
  SELECT count(*) AS audit_logs_count FROM security_audit_logs;
"
echo "Restore verification PASSED for ${DUMP_FILE}."
