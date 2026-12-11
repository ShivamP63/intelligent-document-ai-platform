#!/usr/bin/env bash
# Nightly backup of the shared PostgreSQL server (document AI and Java workflow databases)
# to the private S3 bucket. Installed as a cron job by host-setup.sh; old copies expire
# through the bucket's lifecycle rule.
set -euo pipefail

BUCKET="${BACKUP_BUCKET:?set BACKUP_BUCKET}"
container=$(docker ps --filter label=com.docker.compose.project=docai \
  --filter label=com.docker.compose.service=postgres --format '{{.Names}}' | head -1)
[ -n "$container" ] || { echo "PostgreSQL container not found" >&2; exit 1; }

file="/tmp/postgres-$(date -u +%Y-%m-%dT%H%MZ).sql.gz"
trap 'rm -f "$file"' EXIT
docker exec "$container" sh -c 'pg_dumpall --clean --if-exists -U "$POSTGRES_USER"' | gzip -9 > "$file"
aws s3 cp --only-show-errors "$file" "s3://${BUCKET}/postgres/$(basename "$file")"
echo "Backed up $(du -h "$file" | cut -f1) to s3://${BUCKET}/postgres/$(basename "$file")"
