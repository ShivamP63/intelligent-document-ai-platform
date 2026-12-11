# Project Engineering Instructions

## Core Principles

- Prioritize correctness, security, maintainability and genuine functionality.
- Implement all requested features completely.
- Never conceal defects, failed tests, incomplete functionality or implementation limitations.
- Do not silently change requirements, acceptance criteria or architectural decisions.
- Preserve existing working functionality.
- Avoid unnecessary complexity and vendor lock-in.

## RAG and AI Implementation

- Use genuine embeddings and vector similarity search.
- Never substitute hardcoded responses, fake embeddings or simulated retrieval for actual functionality.
- Ensure retrieved document content genuinely grounds LLM responses.
- Implement appropriate document chunking, metadata filtering, citations and retrieval evaluation.
- Keep embedding and LLM providers modular and replaceable.
- Clearly distinguish development mocks from production implementations.
- Handle retrieval failures and insufficient context explicitly.

## AWS Infrastructure and Security

- Treat existing AWS infrastructure as production infrastructure.
- Use read-only AWS operations by default.
- Obtain explicit user approval before modifying cloud infrastructure or deploying changes.
- Never terminate EC2 instances, delete databases, remove storage volumes, delete S3 objects or destroy infrastructure without explicit approval.
- Never execute Terraform destroy or destructive database migrations without explicit approval.
- Do not modify IAM permissions, security groups, networking or credentials without approval.
- Do not create paid resources or increase existing resource capacity without approval.
- Preserve existing Java and Python application deployments.
- Never expose credentials, tokens, secrets or environment variables.
- Never transmit project data or credentials to unauthorized external services.
- Use least-privilege access.

## Testing and Verification

- Never weaken, delete or bypass tests to make an implementation pass.
- Do not use mocks to falsely demonstrate working production functionality.
- Write meaningful unit, integration and end-to-end tests.
- Verify RAG using real test documents and questions with known answers.
- Report actual test results, including failures.
- Do not claim successful implementation without reproducible evidence.

## Git and Change Management

- Preserve Git history.
- Make small, meaningful and reviewable commits.
- Never force-push or rewrite existing commit history without approval.
- Do not delete branches or unrelated files without approval.
- Obtain approval before merging into the main branch or triggering production deployments.
- Keep changes suitable for independent technical review.

## Reporting

After each implementation phase, report:

1. Features implemented.
2. Files modified.
3. Architectural decisions and reasoning.
4. Tests executed and actual results.
5. Known limitations and unresolved issues.
6. Security and infrastructure implications.
7. AWS resources accessed or modified.
8. Any deviations from the original requirements.

Never misrepresent the project's implementation status.

---

# Project specifics

Facts about this repository and its deployment that the rules above depend on.

## What counts as a production deployment

- **Merging to `main` deploys.** After the checks pass on `main`, `.github/workflows/deploy-backend.yml`
  rebuilds the API on the shared EC2 host (through an OIDC role and SSM), and Vercel deploys the
  frontend (`intelligent-document-ai-demo`, root directory `frontend/`). So merging needs approval:
  open the pull request, report its checks, and ask.
- Running the deploy workflow by hand (`workflow_dispatch`) is also a deployment.
- **SSM commands that change the host count as AWS modifications**, even one-off ones. The same goes
  for Caddy configuration, cron, swap, Docker volumes and the database. Read-only inspection, such as
  `describe-*`, `list-*`, `docker ps`, `free` or a health `curl`, is fine; say when you have done it.
- Merge with `gh pr merge --merge` and do **not** pass `--delete-branch` unless asked.

## The shared host is also running the Java project

- EC2 `i-0bb547fb4c245ab0c` (t4g.small, us-east-2) runs this API **and** the Java
  `enterprise-workflow-platform` (`workflow-api`).
- Java's database `workflow_local` lives in **this project's Postgres container** (`docai-postgres-1`,
  volume `docai_docai_pg_data`). Never recreate, remove or `down -v` that container or volume.
- Java's site reaches its API through Caddy on port 443; this project's API is behind Caddy on 8443.
  Check Java's health (`https://enterprise-workflow-demo.vercel.app/api/health`) after anything that
  touches the host.
- Runbook: `deploy/README.md`. Cost constraint: stay within the existing resources (the AWS account is
  on the Free plan, which ends 2027-05-13).

## Development

- Backend (from `backend/`): `pip install -e ".[dev]"`, `pytest`. Python 3.12 in CI and Docker.
- Frontend (from `frontend/`): Node 22, `npm ci`, `npm run build`, `npx playwright test` (needs the API and
  `npm run dev`), and the browser-only demo with `VITE_DEMO_MODE=true` and `playwright.demo.config.ts`.
- Full local stack: `docker compose up --build` from the root (loopback ports only).
- Never commit `.env`, secrets, or downloaded training data (`backend/training/.cache/`).

## Machine learning

- The plan (milestones M1 to M6) is the source of truth for scope: M1 PDF library, M2 baseline classifier,
  M3 semantic search, M4 RAG with citations, M5 reliability, M6 advanced ML.
- Metrics come only from the reproducible scripts in `backend/training/`, never estimated or rounded up.
  The model card in `backend/app/ml/artifacts/` is what the app and README report.
- Federal Register documents state their own type in publishing metadata. All label-revealing text must
  be removed by `app/ml/preprocess.py`, in training and at prediction time; training refuses to run if
  any survives. Do not weaken that audit to make training pass.
- Data must be legally reusable (public domain or self-created). No real sensitive documents.
