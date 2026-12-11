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
               ├─ app/processing/chunking.py  page-linked passages for search and citations
               ├─ app/search/keyword.py  PostgreSQL full-text search with excerpts
               ├─ app/jobs/              job queue (PostgreSQL) and the worker thread
               ├─ app/ml/                text cleaning, classifier, model files and card
               ├─ app/api/models.py      model card for the UI
               └─ app/api/health.py      version + database check
                     │
                     ▼
              PostgreSQL 16: users, documents, document_pages, document_chunks,
                           processing_jobs, model_versions, classification_results
              Docker volume: original PDFs (/storage/uploads)
```

- **Upload, then background processing.** The upload request validates the PDF, extracts its text
  (milliseconds) and stores the pages, so a scanned or broken PDF is rejected at once with a clear
  message and the text is readable immediately. It also queues a job in the same transaction. If
  saving fails, the stored file is removed.
- **The job queue is a PostgreSQL table** (`processing_jobs`), so there is no extra service and jobs
  survive restarts. A worker thread in the API process claims the oldest due job with
  `SELECT ... FOR UPDATE SKIP LOCKED` (several workers never take the same job), then runs its steps
  (split into passages, classify, embed) in one transaction together with marking it
  succeeded, so a failure leaves no partial results. Failures are retried after 15 s and 30 s, then the
  job is marked failed; users see the state and can try again, and the error is kept for operators
  only. A job left running by a stopped process is requeued after 30 minutes. Uploads wake the
  worker so jobs start at once. The worker can later move to its own container unchanged.
- **Authorization** is enforced in every query (`Document.owner_id == current user`); another
  user's document returns 404, not 403, so its existence is not revealed.
- **Configuration** comes from environment variables (`app/config.py`). Missing or weak
  `JWT_SECRET` stops startup. API docs are disabled when `APP_ENV=production`.
- **Sign-in throttling** is in memory, keyed by email, which is sufficient for one process.
- **Classification** runs in the background job (the model loads once per process). A failure
  is retried like any job step and never affects the upload; `POST /documents/{id}/classify` can
  also run it directly. Each result records the model version,
  confidence, per-class scores and the similarity used for the "not recognised" check, and
  earlier results are kept.
- **Chunks are the unit of retrieval**: each page is split into passages of about 180 words with a
  30-word overlap that never cross a page, ending at a sentence where possible, stored with their
  character offsets and the chunker version. Keyword search, semantic search, hybrid search and cited
  answers all work on the same chunks, so every result and citation names exactly one page.
- **Keyword search** uses a generated `tsvector` column with a GIN index (English stemming), ranks
  with `ts_rank_cd` and keeps the best chunk per page. Excerpts come from `ts_headline` with control
  characters as markers and are returned as plain-text segments, so the UI never renders HTML from
  document text. PostgreSQL-only behaviour is tested against real PostgreSQL, not SQLite.
- **Semantic search** embeds each chunk with BGE-small-en-v1.5 (384 dimensions, MIT licence) run by
  ONNX Runtime inside the API process: no PyTorch, no GPU, no external service, so document text never
  leaves the server. The model files are pinned by revision and SHA-256 and baked into the image at
  build time. `app/embeddings/provider.py` defines the interface; another model or a paid API is a new
  provider plus re-embedding. Vectors live in `chunk_embeddings` keyed by (chunk, model) with no fixed
  dimension, and each model gets its own partial HNSW index (cosine), so two models can coexist during a
  switch. The model adds about 170 MB to the API process (measured; ONNX Runtime's memory arena is off,
  since it otherwise held about 1 GB after a long batch) and embeds a chunk in about 0.16 s on one CPU
  thread. Queries take about 10 ms to embed.
- **Hybrid search** merges keyword (any word) and semantic results by reciprocal rank fusion. It is in
  the API but not the UI, because it scored below semantic search alone (backend/evaluation).
- **Question answering** (`app/answers/`, `POST /api/questions`) retrieves the five pages closest in
  meaning (best chunk per page, the user's own documents only) and sends those passages, numbered and
  labelled with file and page, to the answer model with instructions to use only them, cite them as
  `[n]`, and reply `NOT_FOUND` if they lack the answer. The answer comes back as plain text; citations to
  passages that were not sent are removed, and an answer left with no valid citation is not shown.
  Questions whose closest passage scores below a low similarity cut-off are declined before any model
  call. The model is behind `AnswerModel` (`app/answers/provider.py`); the one configured is
  `openai/gpt-oss-120b` on Groq's free plan through its OpenAI-compatible API, with low reasoning effort
  to save tokens. When no key is set, Groq answers 429 (the API then rests it for the time it asks), it
  fails, or its answer is uncited, the API quotes the closest sentences instead (local embeddings, no
  external call), and says why. There is deliberately no automatic switch to a paid model. Document
  text is untrusted, so the prompt treats passages as data and the UI never renders answers as HTML.
  Each question adds a row to `question_usage` (outcome, model, prompt version, tokens, latency;
  no question or answer text) that also enforces a daily limit per user.
- **The model is data, not code**: weights are JSON, checked against the SHA-256 in the model
  card before loading. Training (`backend/training/`) runs offline; the server never trains.

## Planned growth (see roadmap)

1. **Reliability:** background processing with visible job state and retries (done early, in M3).

The host has 2 GB of RAM shared with another API, so models must stay small (scikit-learn,
ONNX-sized embedding models or a pay-per-use embedding API), not PyTorch-scale.
