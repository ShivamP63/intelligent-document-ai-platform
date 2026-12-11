# Intelligent Document AI Platform

A Python full-stack application for uploading text-based PDFs, extracting their text page by
page, reading it back from a private, per-user document library, and classifying each document
with a trained and evaluated model, and searching inside documents by meaning or by exact words.
Cited question answering is next (see [the roadmap](docs/roadmap.md)).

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
- Document-type classification on upload, with confidence, an explicit "not recognised" result
  for unfamiliar documents, re-classification, and a model card in the app (see below).
- Background processing: an upload returns as soon as the text is extracted, and a job queue in
  PostgreSQL then indexes the document for search and classifies it, with retries, a visible status
  and "Try again" after a failure.
- Search inside your documents, one result per page with an excerpt, opening the document at that
  page:
  - **By meaning** (the default): embeddings from BGE-small-en-v1.5 run locally with ONNX Runtime
    (no external service), stored and searched with pgvector. Finds the right page in the top 5 for
    0.925 of the evaluation questions, against 0.700 for keyword search.
  - **By exact words**: PostgreSQL full-text search. It asks for every word first and, if no page
    has them all, shows the pages with the most of them and says so.
  - A hybrid of the two (reciprocal rank fusion) is available in the API; on this evaluation it
    scored below meaning alone, so the app does not use it.
  - All three are scored on a fixed set of questions with known answer pages (see
    [backend/evaluation](backend/evaluation/README.md)).
- Questions answered from your own documents, citing the pages used (retrieval-augmented generation):
  - The five passages closest in meaning are sent to an open model, `openai/gpt-oss-120b`, on
    [Groq's free plan](https://console.groq.com), which must answer only from them and cite them as
    `[1]`, `[2]`. Citations to passages it was not given are removed, and an answer that cites nothing
    is not shown.
  - When the documents do not hold the answer it says so instead of guessing: questions far from every
    passage are declined before any model call, and the model replies `NOT_FOUND` for the rest.
  - When the free quota is used up, the model fails or no key is set, the answer quotes the closest
    sentences from the documents instead, with their pages. The app never switches to a paid model.
  - A daily limit per user (20 by default). Usage is recorded without the question or answer text.
  - Scored on the 40 retrieval questions plus 14 the documents cannot answer: with Groq, 0.775 of answers
    state the expected facts, 0.875 cite a page holding the answer, and all 14 unanswerable questions are
    declined; 4 answers misread a correctly cited page, so the app asks readers to check citations (see
    [backend/evaluation/answers](backend/evaluation/answers/README.md)).
- A browser-only demo mode (`VITE_DEMO_MODE=true`) that extracts text with pdf.js and keeps it
  in the browser, for running the UI without a backend.

Scanned or image-only PDFs are rejected; OCR is not implemented.

## Document-type classifier

Each upload is classified as one of four Federal Register document types (Rule, Proposed rule,
Notice, Presidential document) by a TF-IDF and logistic-regression model trained on public-domain
Federal Register documents. Results on 329 test documents published October to December 2025,
after all training data:

| | Macro F1 | Accuracy |
|---|---|---|
| Model | 0.95 | 95.1% |
| Majority-class baseline | 0.11 | 27.4% |

| Type | Precision | Recall | F1 | Test documents |
|---|---|---|---|---|
| Rule | 0.92 | 0.99 | 0.95 | 90 |
| Proposed rule | 0.98 | 0.92 | 0.95 | 90 |
| Notice | 0.98 | 0.91 | 0.94 | 90 |
| Presidential document | 0.94 | 1.00 | 0.97 | 59 |

- Publishing metadata that states the type is removed before training and prediction, and
  training refuses to run if any survives. With it left in, the same model scores a macro F1 of
  0.96, so the content itself carries most of the signal.
- Documents unlike the training data are shown as **not recognised** rather than given a label
  (0.6% of real test documents were flagged; all
  8 of a small hand-written set of invoices, letters and similar were flagged, a sanity
  check rather than a measured rate). Predictions under 60% confidence are marked uncertain.
- 40 test documents run as PDFs through the upload path: 100% correct.

Data, method, limitations and how to retrain: [backend/training/README.md](backend/training/README.md).
Every figure comes from the model card `backend/app/ml/artifacts/document-type-v1.card.json`,
written by the training script.

## Architecture

```mermaid
flowchart LR
    UI[React + TypeScript on Vercel] -->|HTTPS, /api rewrite| CADDY[Caddy TLS on EC2]
    CADDY --> API[FastAPI]
    API --> PDF[pypdf extraction]
    API --> DB[(PostgreSQL + pgvector)]
    API -->|question + retrieved passages| LLM[Groq free plan: gpt-oss-120b]
    CI[GitHub Actions] -->|OIDC + SSM| API
```

The React app calls same-origin `/api/...` URLs; Vercel forwards them over HTTPS to the API on
a single shared EC2 host. Details, costs and runbooks are in [deploy/README.md](deploy/README.md).

| Layer | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic, pypdf, PyJWT, pwdlib (Argon2) |
| Machine learning | scikit-learn (TF-IDF, logistic regression), ONNX Runtime, Hugging Face tokenizers, NumPy |
| Frontend | React 19, TypeScript, Vite |
| Data | PostgreSQL 16 |
| Search | pgvector (HNSW) with local BGE-small-en-v1.5 embeddings via ONNX Runtime; PostgreSQL full-text search; both over page-linked chunks |
| Question answering | Semantic retrieval, then `openai/gpt-oss-120b` on Groq's free plan (OpenAI-compatible API over httpx) with checked page citations; local quoted-sentence fallback |
| Tests | pytest (API, auth, validation, isolation, classifier; search and data migrations on real PostgreSQL), Alembic up/down, Playwright end-to-end, retrieval and answer evaluation |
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
backend/    FastAPI app (app/), Alembic migrations, pytest suite, classifier training (training/),
            retrieval evaluation (evaluation/)
frontend/   React + TypeScript app, Playwright tests, Vercel and nginx config
deploy/     Production compose file, host deploy/backup/setup scripts, operations guide
docs/       Architecture, API design, roadmap and progress log
ml/         Reserved for classifier training and evaluation (milestone 2)
```

## License

Not yet licensed; all rights reserved by the author.
