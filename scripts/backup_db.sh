#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

if [[ -z "${MYSQL_HOST:-}" || -z "${MYSQL_USER:-}" || -z "${MYSQL_DATABASE:-}" ]]; then
  echo "Usage: MYSQL_HOST=localhost MYSQL_USER=hopeconnect_user MYSQL_PASSWORD=... MYSQL_DATABASE=hopeconnect ./scripts/backup_db.sh"
  exit 1
fi

OUT_FILE="${BACKUP_DIR}/hopeconnect_${TIMESTAMP}.sql.gz"
mysqldump -h "$MYSQL_HOST" -u "$MYSQL_USER" -p"${MYSQL_PASSWORD:-}" --single-transaction --routines --triggers "$MYSQL_DATABASE" | gzip > "$OUT_FILE"
echo "Backup written to $OUT_FILE"
