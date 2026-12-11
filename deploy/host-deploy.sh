#!/usr/bin/env bash
# Builds and restarts the document API on the EC2 host. Run as root from /opt/docai
# with the commit already checked out (the GitHub deploy workflow does both through SSM).
# Only the "api" container is replaced: PostgreSQL, which the Java API shares, is untouched.
set -euo pipefail

SHA="${1:?usage: host-deploy.sh <git-sha>}"
cd /opt/docai
export GIT_SHA="$SHA"
compose=(docker compose -p docai -f deploy/compose.prod.yml --env-file /opt/docai/.env)

echo "Building docai-api:${SHA}"
"${compose[@]}" build api
"${compose[@]}" up -d --no-deps api

echo "Waiting for the new API to report version ${SHA}"
for _ in $(seq 1 40); do
  if curl -fsS http://127.0.0.1:8000/api/health 2>/dev/null | grep -q "\"version\":\"${SHA}\""; then
    echo "Document API healthy: $(curl -fsS http://127.0.0.1:8000/api/health)"
    # The Java API is not changed by this deploy; report it so a shared-host problem is noticed.
    echo "Java API: $(curl -fsS --max-time 5 http://127.0.0.1:8080/api/health || echo 'not responding')"
    # Keep the two newest API images so a rollback is one command (see deploy/README.md).
    docker images docai-api --format '{{.CreatedAt}}\t{{.Repository}}:{{.Tag}}' | sort -r | tail -n +3 | cut -f2 \
      | xargs -r docker rmi >/dev/null 2>&1 || true
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 3
done

echo "The new API did not become healthy. Recent logs:"
docker logs --tail 80 docai-api-1 || true
exit 1
