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

## Database image (pgvector)

`docai-postgres-1` runs `deploy/postgres/Dockerfile`: the exact `postgres:16-alpine` image the host
has always run (pinned by digest: PostgreSQL 16.16, Alpine 3.24) plus pgvector 0.8.7 built from a
pinned commit. Same PostgreSQL binary, same C library, same text sort order, so the existing data
directory, which also holds the Java database, is used unchanged. Public pgvector images are
Debian-based and sort text differently, which could silently corrupt text indexes here.

A normal deploy never touches this container. Moving it is done by hand, through SSM, one stage
at a time with `deploy/postgres-image.sh` (CI rehearses the same sequence in the `postgres-image` job):

| Stage | What it does | Effect on the apps |
|---|---|---|
| `check before` | `amcheck` on every B-tree index (detects a changed sort order) and row counts of every table | none (adds and removes the `amcheck` extension) |
| `backup` | fresh `pg_dumpall` to S3, restored into a throwaway container with no network, row counts compared | none |
| `build` | builds `docai-postgres:16-pgvector0.8.7` on the host | none (CPU for a minute or two) |
| `switch` | recreates the container on the new image, same volume; waits for PostgreSQL and both APIs | a few seconds of downtime for both apps |
| `check after` | as `check before`, then compares row counts | none |
| `rollback` | recreates the container on the original image (`compose.postgres-original.yml`) | a few seconds of downtime |

```bash
cd /opt/docai && bash deploy/postgres-image.sh <stage>
```

Rollback is only possible while no database uses the `vector` extension; once semantic search
creates it, roll back by restoring the backup taken before the switch instead.

## Background jobs

The API runs a job worker thread that chunks, classifies and embeds uploads, one job at a time in
upload order. The reader shows each job's step and, while embedding, "N of M passages" with a bar.
To see the queue, what is running, recent failures (with their internal error) and measured job
durations (read-only):

```bash
docker exec docai-api-1 python -m app.jobs.status            # --days 30 for a longer window
```

Users can retry a failed job from the reader ("Try again"). On shutdown (a deploy or restart) the
worker stops the running job at its next checkpoint (embedding checks every 8 passages, about 2 s),
puts it straight back in the queue without counting the attempt, and the new container picks it up.
A job whose process died without shutting down (a crash or `kill -9`) is requeued after 30 minutes.

## Question answering (Groq)

Written answers need a free Groq API key in `/opt/docai/.env` as `GROQ_API_KEY=...` (create it at
console.groq.com; no card is needed for the free plan). Without it the API still answers, by quoting
the closest sentences. Adding or changing the key is a change to the host: recreate only the API
container afterwards, as a deploy does:

```bash
cd /opt/docai && GIT_SHA=$(git rev-parse HEAD) docker compose -p docai -f deploy/compose.prod.yml --env-file .env up -d --no-deps api
```

- The key is sent only to `api.groq.com`. The question and up to five retrieved passages from the
  user's own documents go to Groq with each question; Groq's documentation says it does not keep
  prompts or responses by default.
- The free plan's limits are per Groq organisation (about 8,000 tokens a minute and 200,000 a day for
  `openai/gpt-oss-120b` when this was written; check the account's Limits page). A question uses about
  2,000 tokens. When Groq answers 429 the API stops calling it for the time it asks (60 s if it does not
  say) and quotes sentences meanwhile. It never switches to a paid model.
- Per-user limit: `QUESTIONS_PER_DAY` (20 by default). To see usage (read-only; no question text is stored):

```bash
docker exec docai-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d docai_local -c "select date(created_at), outcome, fallback_reason, count(*), sum(prompt_tokens + completion_tokens) as tokens from question_usage group by 1, 2, 3 order by 1 desc"'
```

## Rules for the shared host

- Never run `docker compose down -v`, or recreate the `postgres` service, on the host: the
  Java API's data lives in the same volume. Take a backup first if it is ever necessary.
- `deploy/host-setup.sh <bucket>` (idempotent) installs the swap file and the backup cron job.
- Costs (December 2026, before Free Plan credits): about $3.60/month for the public IPv4
  address and $2.40/month for the 30 GB disk; the instance itself is covered by the Free Plan.
