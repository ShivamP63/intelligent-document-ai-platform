# Roadmap

Releases are tagged only when their definition of done is met.

- [x] **M1: PDF library (v0.1.0).** Validated text-PDF upload, page extraction, PostgreSQL
  persistence, accounts with per-user libraries, React library and reader, CI, and a live
  deployment on Vercel + EC2.
- [x] **M2: Baseline classifier.** Public-domain Federal Register dataset (four document types,
  split by publication date), leakage audit, TF-IDF + logistic regression, held-out
  precision/recall/F1 and confusion matrix, versioned model with a model card, "not recognised"
  detection for unfamiliar documents, classification API and UI.
- [x] **M3: Semantic search.** Page-linked chunks, embeddings, pgvector similarity search with
  source excerpts.
  - [x] Page-linked chunks (never crossing a page), keyword search with highlighted excerpts,
    and a retrieval evaluation set with known answer pages, scored for keyword search.
  - [x] Background processing for uploads (brought forward from M5, so embedding never slows uploads):
    a PostgreSQL job queue with retries, stale-job recovery and visible job state.
  - [x] pgvector on the existing PostgreSQL container (pinned image, staged switch with a verified
    backup and index checks, rehearsed in CI; switched in production on 2026-12-11).
  - [x] Local embeddings (BGE-small-en-v1.5, ONNX Runtime), semantic and hybrid search, scored on the
    same set: semantic hit@5 0.925 against 0.700 for keyword search; hybrid 0.850.
- [x] **M4: Question answering with citations.** Retrieval-augmented answers that cite pages,
  with a small evaluation set for retrieval success and citation correctness.
  - [x] `POST /api/questions`: semantic retrieval, an answer model behind a provider interface (Groq free
    plan, `openai/gpt-oss-120b`), checked page citations, explicit "not in your documents", a quoted-sentence
    fallback with no paid model, a daily limit per user, and an Ask panel with clickable citations.
  - [x] Evaluation: the 40 retrieval questions with expected facts, plus 14 questions the corpus cannot
    answer; scored for the quoted fallback.
  - [x] Groq model scored on the same set: answer correct 0.775, citation correct 0.875, all 14 unanswerable questions declined.
  - [x] Deployed with the Groq key on the host (2026-12-12); checked live with a cited answer and a declined off-topic question.
- [ ] **M5: Pipeline reliability.** Background processing, retries, visible job state.
  - [x] Job queue, retries with backoff, stale-job recovery and failed/retry states in the UI (built in M3).
  - [x] Clean stop on shutdown: a deploy returns the running job to the queue at once, without using an attempt.
  - [x] Visible progress (step, passages embedded) and `GET /api/documents/{id}/processing` with job history.
  - [x] Several PDFs per upload, each with its own state; operator status command with measured durations.
  - [x] Deployed 2026-12-12; on the production host a 50-page document takes about 2 min 40 s (352 passages).
- [ ] **M6: Advanced ML.** Model comparison and experiment tracking.
- [ ] **M7: MCP server.** Expose the existing search and cited answers to MCP clients (for example
  Claude Desktop or Claude Code) through the Model Context Protocol. A thin layer over the API: no
  retrieval or answering of its own, so RAG stays in the backend.
  - [ ] Read-only tools: `list_documents`, `search_documents` (semantic or keyword, with page
    excerpts) and `ask_question` (cited answer, or "not in your documents").
  - [ ] Each call made with the user's own API token, so a client sees only that user's library and
    the per-user answer limit still applies.
  - [ ] Runs locally first (stdio) against the live API: no new AWS resources.
  - [ ] Tests against a real API and database, plus a documented check from an MCP client.
  - [ ] Later, only with approval: a hosted endpoint on the shared host, with proper authorisation.
