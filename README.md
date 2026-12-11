# Intelligent Document AI Platform

A Python full-stack application for uploading text-based PDFs, extracting their text page by
page, and reading it back from a private, per-user document library. It is the foundation for
the planned document classification, semantic search and cited question answering
(see [the roadmap](docs/roadmap.md)).

[Live application](https://intelligent-document-ai-demo.vercel.app/) · [Architecture](docs/architecture.md) · [API](docs/api-design.md) · [Operations](deploy/README.md)

## What works today

- Account registration and sign-in with JWT bearer tokens; passwords hashed with Argon2.
- Sign-in brute-force protection: five failed attempts lock an account for 15 minutes.
- Upload of text PDFs up to 10 MB and 50 pages, with validation of extension, content type,
  PDF signature, encryption, page count and extracted-text size.
- Page-by-page text extraction with `pypdf`, stored in PostgreSQL.
- A document library (filter by name, upload date) and a page reader (jump to page, copy a
  page's text); every query is scoped to the signed-in user.
- Drag-and-drop upload with checks in the browser before sending, and document deletion
  that removes the stored file, its pages and the database record.
- A browser-only demo mode (`VITE_DEMO_MODE=true`) that extracts text with pdf.js and keeps it
  in the browser, for running the UI without a backend.

Scanned or image-only PDFs are rejected; OCR is not implemented.

## Architecture

```mermaid
flowchart LR
    UI[React + TypeScript on Vercel] -->|HTTPS, /api rewrite| CADDY[Caddy TLS on EC2]
    CADDY --> API[FastAPI]
    API --> PDF[pypdf extraction]
    API --> DB[(PostgreSQL)]
    CI[GitHub Actions] -->|OIDC + SSM| API
```

The React app calls same-origin `/api/...` URLs; Vercel forwards them over HTTPS to the API on
a single shared EC2 host. Details, costs and runbooks are in [deploy/README.md](deploy/README.md).

| Layer | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic, pypdf, PyJWT, pwdlib (Argon2) |
| Frontend | React 19, TypeScript, Vite |
| Data | PostgreSQL 16 |
| Tests | pytest (API, auth, validation, isolation), Alembic up/down on PostgreSQL, Playwright end-to-end |
| Delivery | Docker Compose, GitHub Actions, AWS EC2 + Systems Manager, GitHub OIDC, Caddy, Vercel |

## Run it locally

Requires Docker.

```bash
docker compose up -d --build --wait
```

- App: http://localhost:5174
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/api/health

All ports are bound to `127.0.0.1`. Optional settings (database password, JWT secret) go in a
`.env` file; see `.env.example`. Stop with `docker compose down` (add `-v` to delete the data).

### Backend only

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest
export JWT_SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
alembic upgrade head        # needs PostgreSQL on localhost:5434 or DATABASE_URL
uvicorn app.main:app --reload --port 8000
```

The API refuses to start without a `JWT_SECRET` of at least 32 characters.

### Frontend only

```bash
cd frontend
npm ci
npm run dev                  # http://localhost:5174; set VITE_API_BASE_URL or VITE_DEMO_MODE=true
```

## Continuous integration and deployment

Every push and pull request runs [`checks.yml`](.github/workflows/checks.yml):

- API tests on SQLite with generated PDFs: upload, validation, sign-in, throttling, per-user isolation, configuration
- Alembic migrations applied, rolled back and re-applied on PostgreSQL
- Frontend type check and production build
- The full Docker stack driven by Playwright: sign up, upload, read, sign out, sign in, reload
- The browser-only demo mode, verifying it never calls the API

When the checks pass on `main`, [`deploy-backend.yml`](.github/workflows/deploy-backend.yml)
deploys the API to EC2 using a short-lived OIDC role (no stored AWS keys). Vercel deploys the
frontend from `main`.

## Repository layout

```text
backend/    FastAPI app (app/), Alembic migrations, pytest suite
frontend/   React + TypeScript app, Playwright tests, Vercel and nginx config
deploy/     Production compose file, host deploy/backup/setup scripts, operations guide
docs/       Architecture, API design, roadmap and progress log
ml/         Reserved for classifier training and evaluation (milestone 2)
```

## License

Not yet licensed; all rights reserved by the author.
