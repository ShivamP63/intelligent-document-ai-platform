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
               └─ app/api/health.py      version + database check
                     │
                     ▼
              PostgreSQL 16: users, documents, document_pages
              Docker volume: original PDFs (/storage/uploads)
```

- **Processing is synchronous**: the upload request extracts the text and stores pages in one
  transaction. If saving fails, the stored file is removed. Background jobs are milestone 5.
- **Authorization** is enforced in every query (`Document.owner_id == current user`); another
  user's document returns 404, not 403, so its existence is not revealed.
- **Configuration** comes from environment variables (`app/config.py`). Missing or weak
  `JWT_SECRET` stops startup. API docs are disabled when `APP_ENV=production`.
- **Sign-in throttling** is in memory, keyed by email, which is sufficient for one process.

## Planned growth (see roadmap)

1. **Classification:** a TF-IDF + logistic-regression baseline trained on a licensed public
   dataset, versioned and evaluated on a held-out split; predictions stored per document.
2. **Semantic search:** page-linked chunks with embeddings in PostgreSQL via `pgvector`,
   on the same database server (no extra infrastructure).
3. **Question answering:** retrieval over a user's own chunks, an LLM API for generation,
   and answers that cite document pages.
4. **Reliability:** background processing with visible job state and retries.

The host has 2 GB of RAM shared with another API, so models must stay small (scikit-learn,
ONNX-sized embedding models or a pay-per-use embedding API), not PyTorch-scale.
