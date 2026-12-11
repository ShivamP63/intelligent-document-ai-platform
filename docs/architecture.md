# Architecture

## Current system (v0.1)

```text
Browser ──HTTPS──▶ Vercel (React build, /api/* rewrite)
                     │ HTTPS :8443
                     ▼
              Caddy on EC2 (TLS, Let's Encrypt IP certificate)
                     │ 127.0.0.1:8000
                     ▼
              FastAPI (uvicorn, one process)
               ├─ app/api/auth.py        register, sign-in, JWT verification, sign-in throttle
               ├─ app/api/documents.py   upload, list, metadata, pages (owner-scoped)
               ├─ app/processing/pdf.py  pypdf extraction and limits
               ├─ app/ml/                text cleaning, classifier, model files and card
               ├─ app/api/models.py      model card for the UI
               └─ app/api/health.py      version + database check
                     │
                     ▼
              PostgreSQL 16: users, documents, document_pages,
                           model_versions, classification_results
              Docker volume: original PDFs (/storage/uploads)
```

- **Processing is synchronous**: the upload request extracts the text and stores pages in one
  transaction. If saving fails, the stored file is removed. Background jobs are milestone 5.
- **Authorization** is enforced in every query (`Document.owner_id == current user`); another
  user's document returns 404, not 403, so its existence is not revealed.
- **Configuration** comes from environment variables (`app/config.py`). Missing or weak
  `JWT_SECRET` stops startup. API docs are disabled when `APP_ENV=production`.
- **Sign-in throttling** is in memory, keyed by email, which is sufficient for one process.
- **Classification** runs in the upload request after extraction (milliseconds; the model loads
  once per process). A classifier failure is logged and the upload still succeeds without a
  result; `POST /documents/{id}/classify` can run it again. Each result records the model version,
  confidence, per-class scores and the similarity used for the "not recognised" check, and
  earlier results are kept.
- **The model is data, not code**: weights are JSON, checked against the SHA-256 in the model
  card before loading. Training (`backend/training/`) runs offline; the server never trains.

## Planned growth (see roadmap)

1. **Semantic search:** page-linked chunks with embeddings in PostgreSQL via `pgvector`,
   on the same database server (no extra infrastructure).
2. **Question answering:** retrieval over a user's own chunks, an LLM API for generation,
   and answers that cite document pages.
3. **Reliability:** background processing with visible job state and retries.

The host has 2 GB of RAM shared with another API, so models must stay small (scikit-learn,
ONNX-sized embedding models or a pay-per-use embedding API), not PyTorch-scale.
