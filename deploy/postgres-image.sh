#!/usr/bin/env bash
# Moves the shared PostgreSQL container to the image in deploy/postgres (the same pinned
# postgres:16-alpine plus pgvector) and, if needed, back. The data directory is not converted:
# both images run the same PostgreSQL 16.16 binary and C library, so the container is simply
# recreated on the same volume. Run as root from /opt/docai through SSM, one stage at a time:
#
#   backup          fresh pg_dumpall to S3, restored into a throwaway container and compared
#                   table by table with the live databases
#   check <label>   index integrity (amcheck, including text sort order) and row counts of every
#                   database; with label "after" or "rolled-back" it compares with "before"
#   build           build the new image (both apps keep running)
#   switch          recreate the container on the new image (a few seconds of downtime), then wait
#                   for PostgreSQL, the document API and the Java API
#   rollback        recreate it on the original image (deploy/compose.postgres-original.yml)
#   verify-dump <file.sql.gz>   restore a local dump into a throwaway container and compare (used by CI)
#
# Environment: DOCAI_DIR (/opt/docai), ENV_FILE (/opt/docai/.env), BACKUP_BUCKET (read from the
# backup cron file if unset), SKIP_APP_CHECKS=1 to skip the API health checks (CI).
set -euo pipefail

cd "${DOCAI_DIR:-/opt/docai}"
ENV_FILE="${ENV_FILE:-/opt/docai/.env}"
CONTAINER=docai-postgres-1
NEW_IMAGE=docai-postgres:16-pgvector0.8.7
RESTORE=docai-restore-check
STATE=/var/tmp/docai-postgres-image
mkdir -p "$STATE"
base=(docker compose -p docai -f deploy/compose.prod.yml --env-file "$ENV_FILE")
original=(docker compose -p docai -f deploy/compose.prod.yml -f deploy/compose.postgres-original.yml --env-file "$ENV_FILE")

# psql in a container as its superuser: sql <container> <database> <statement>
sql() {
  local container=$1 db=$2 statement=$3
  docker exec -i "$container" sh -c 'psql -X -At -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}" -d "$1" -c "$2"' sh "$db" "$statement"
}

databases() {
  sql "$1" postgres "select datname from pg_database where not datistemplate and datname <> 'postgres' order by 1"
}

# One line per table: database.schema.table=rows
row_counts() {
  local container=$1 db
  for db in $(databases "$container"); do
    sql "$container" "$db" "select '$db.' || table_schema || '.' || table_name || '=' ||
      (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text
      from information_schema.tables
      where table_schema not in ('pg_catalog', 'information_schema') and table_type = 'BASE TABLE' order by 1"
  done
}

# Checks every B-tree index against its table (heapallindexed). A changed text sort order makes
# this fail, so it is the direct test that the data directory is still valid under the image.
amcheck() {
  local container=$1 db had checked
  for db in $(databases "$container"); do
    had=$(sql "$container" "$db" "select count(*) from pg_extension where extname = 'amcheck'")
    sql "$container" "$db" "create extension if not exists amcheck" >/dev/null
    checked=$(sql "$container" "$db" "select count(bt_index_check(c.oid, true)) from pg_index i
      join pg_class c on c.oid = i.indexrelid join pg_am a on a.oid = c.relam
      where a.amname = 'btree' and i.indisvalid and i.indisready and c.relpersistence <> 't'")
    [ "$had" = 0 ] && sql "$container" "$db" "drop extension amcheck" >/dev/null
    echo "  $db: $checked B-tree indexes verified"
  done
}

wait_healthy() {
  for _ in $(seq 1 60); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$CONTAINER" 2>/dev/null)" = healthy ] && return 0
    sleep 2
  done
  echo "PostgreSQL did not become healthy" >&2; docker logs --tail 50 "$CONTAINER" >&2; return 1
}

wait_apps() {
  [ "${SKIP_APP_CHECKS:-0}" = 1 ] && return 0
  local api="" java=""
  for _ in $(seq 1 40); do
    api=$(curl -fsS --max-time 5 http://127.0.0.1:8000/api/health 2>/dev/null || true)
    java=$(curl -fsS --max-time 5 http://127.0.0.1:8080/api/health 2>/dev/null || true)
    if echo "$api" | grep -q '"database":"ok"' && echo "$java" | grep -q '"status":"ok"'; then
      echo "Document API: $api"; echo "Java API: $java"; return 0
    fi
    sleep 3
  done
  echo "Apps not healthy after the switch. Document API: ${api:-no answer}. Java API: ${java:-no answer}" >&2
  return 1
}

# Restores a gzipped pg_dumpall from stdin into a throwaway container (no network, data in memory)
# and compares its row counts with the live server.
verify_dump() {
  docker rm -f "$RESTORE" >/dev/null 2>&1 || true
  trap 'docker rm -f "$RESTORE" >/dev/null 2>&1 || true' RETURN
  docker run -d --name "$RESTORE" --network none -e POSTGRES_PASSWORD=restore-check-only \
    --tmpfs /var/lib/postgresql/data:size=1g \
    postgres:16-alpine@sha256:f377d590e5474681d4d7838635031a2b50647923b7abfa803ce9b5ff35d5c663 >/dev/null
  for _ in $(seq 1 60); do
    docker logs "$RESTORE" 2>&1 | grep -q "PostgreSQL init process complete" \
      && docker exec "$RESTORE" pg_isready -U postgres >/dev/null 2>&1 && break
    sleep 1
  done
  local errors
  errors=$(gunzip | docker exec -i "$RESTORE" psql -X -q -U postgres -d postgres 2>&1 >/dev/null | grep -E '^(psql:.*)?ERROR' || true)
  # Expected on a fresh server: the dump drops and recreates roles that differ there; report the rest.
  [ -n "$errors" ] && { echo "Restore messages:"; echo "$errors" | head -20; }
  row_counts "$RESTORE" > "$STATE/restored.txt"
  row_counts "$CONTAINER" > "$STATE/live.txt"
  if diff -u "$STATE/live.txt" "$STATE/restored.txt"; then
    echo "Restore verified: $(wc -l < "$STATE/live.txt") tables, row counts identical to the live server"
  else
    echo "Restored row counts differ from the live server (diff above)" >&2; return 1
  fi
}

stage=${1:?usage: postgres-image.sh backup|check <label>|build|switch|rollback|verify-dump <file>}
case "$stage" in
  backup)
    BACKUP_BUCKET=${BACKUP_BUCKET:-$(grep -o 'BACKUP_BUCKET=[^ ]*' /etc/cron.d/docai-backup | cut -d= -f2)}
    out=$(BACKUP_BUCKET="$BACKUP_BUCKET" bash deploy/backup-db.sh)
    echo "$out"
    key=$(echo "$out" | grep -o 's3://[^ ]*' | tail -1)
    echo "$key" > "$STATE/backup-key"
    aws s3 cp --only-show-errors "$key" - | verify_dump
    ;;
  verify-dump)
    verify_dump < "${2:?file}"
    ;;
  check)
    label=${2:?label: before, after or rolled-back}
    echo "Image: $(docker inspect -f '{{.Config.Image}}' "$CONTAINER"); $(sql "$CONTAINER" postgres 'select version()')"
    amcheck "$CONTAINER"
    row_counts "$CONTAINER" > "$STATE/counts-$label.txt"
    echo "  $(wc -l < "$STATE/counts-$label.txt") tables counted"
    echo "  pgvector available: $(sql "$CONTAINER" postgres "select coalesce((select default_version from pg_available_extensions where name = 'vector'), 'no')")"
    if [ "$label" != before ] && [ -f "$STATE/counts-before.txt" ]; then
      if diff -u "$STATE/counts-before.txt" "$STATE/counts-$label.txt"; then
        echo "  row counts identical to before"
      else
        echo "  row counts changed since 'before' (diff above; users may have added data)"
        [ "${STRICT_COUNTS:-0}" = 1 ] && exit 1
      fi
    fi
    ;;
  build)
    "${base[@]}" build postgres
    docker run --rm --entrypoint sh "$NEW_IMAGE" -c 'postgres --version; cat /etc/alpine-release; ls /usr/local/share/postgresql/extension/vector.control'
    ;;
  switch)
    docker image inspect "$NEW_IMAGE" >/dev/null 2>&1 || { echo "Build the image first: $0 build" >&2; exit 1; }
    start=$(date +%s)
    "${base[@]}" up -d --no-deps --no-build postgres
    wait_healthy
    echo "PostgreSQL healthy on $NEW_IMAGE after $(( $(date +%s) - start ))s"
    wait_apps
    ;;
  rollback)
    start=$(date +%s)
    "${original[@]}" up -d --no-deps --no-build postgres
    wait_healthy
    echo "PostgreSQL healthy on the original image after $(( $(date +%s) - start ))s"
    wait_apps
    ;;
  *)
    echo "unknown stage: $stage" >&2; exit 2
    ;;
esac
