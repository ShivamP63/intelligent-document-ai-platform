# Deployment and operations

The backend runs on a single, low-cost EC2 host that it shares with the Java workflow
platform. Nothing else is provisioned: no load balancer, managed database or NAT gateway.

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| V[Vercel: React app]
    V -->|HTTPS :8443, /api/*| C[Caddy on EC2]
    C -->|127.0.0.1:8000| A[FastAPI container]
    A --> P[(PostgreSQL container)]
    J[Java workflow API] --> P
    P -.->|nightly pg_dumpall| S[(Private S3 bucket)]
    G[GitHub Actions] -->|OIDC role + SSM| H[host-deploy.sh]
```

## Host layout

| Item | Value |
|---|---|
| Instance | `portfolio-shared-host`, t4g.small (ARM64, 2 GB RAM + 2 GB swap), Ubuntu 24.04, us-east-2 |
| Code | Git checkout at `/opt/docai`; secrets in `/opt/docai/.env` (never committed) |
| Containers | Compose project `docai`: `docai-api-1`, `docai-postgres-1` (`deploy/compose.prod.yml`) |
| HTTPS | Caddy, `https://<host-ip>:8443` → `127.0.0.1:8000`, with a short-lived Let's Encrypt IP certificate. Port 443 belongs to the Java API. |
| Shared database | `docai-postgres-1` also holds the Java API's `workflow_local` database |
| Backups | `deploy/backup-db.sh`, daily at 07:15 UTC, to `s3://portfolio-document-uploads-…/postgres/`, kept 14 days |
| Access | AWS Systems Manager only; no SSH port is open |

## Deploying

Merging to `main` runs the checks; when they pass, **Deploy backend** signs in to AWS through
GitHub OIDC (role `portfolio-docai-github-deploy`, allowed only for `main` of this repository)
and asks the host, through SSM, to check out the commit and run `deploy/host-deploy.sh`.

The script rebuilds and restarts **only** the API container, waits until `/api/health`
reports the new commit, and prints the Java API's health as well. Repository variables used:
`AWS_DEPLOY_ROLE_ARN` and `AWS_INSTANCE_ID` (neither is secret).

Run a deploy by hand from the Actions tab (**Deploy backend → Run workflow**).

## Rolling back

The host keeps the two newest API images. To return to the previous one through SSM:

```bash
cd /opt/docai
docker images docai-api                       # find the previous tag (a commit SHA)
git checkout --detach <previous-sha>
GIT_SHA=<previous-sha> docker compose -p docai -f deploy/compose.prod.yml --env-file .env up -d --no-deps api
```

## Restoring a backup

```bash
aws s3 ls s3://<bucket>/postgres/
aws s3 cp s3://<bucket>/postgres/<file>.sql.gz - | gunzip | docker exec -i docai-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d postgres'
```

The dump contains both databases (`docai_local` and `workflow_local`) and drops existing
objects before recreating them, so stop both APIs first.

## Background jobs

The API runs a job worker thread that indexes and classifies uploads. To see failed or stuck jobs
(read-only):

```bash
docker exec docai-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d docai_local -c "select id, document_id, status, attempts, last_error, updated_at from processing_jobs where status <> '\''succeeded'\'' order by id desc limit 20"'
```

Users can retry a failed job from the reader ("Try again"). A job cut off by a deploy or restart is
requeued automatically after 10 minutes.

## Rules for the shared host

- Never run `docker compose down -v`, or recreate the `postgres` service, on the host: the
  Java API's data lives in the same volume. Take a backup first if it is ever necessary.
- `deploy/host-setup.sh <bucket>` (idempotent) installs the swap file and the backup cron job.
- Costs (December 2026, before Free Plan credits): about $3.60/month for the public IPv4
  address and $2.40/month for the 30 GB disk; the instance itself is covered by the Free Plan.
