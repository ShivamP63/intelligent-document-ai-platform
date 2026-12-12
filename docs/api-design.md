# API

All routes are under `/api`. Account and document routes need `Authorization: Bearer <token>` from
register or sign-in. Errors use FastAPI's `{"detail": ...}` body.

| Method | Route | Description |
|---|---|---|
| GET | `/health` | `{"status","version","database"}`; 503 if the database is unavailable |
| POST | `/auth/register` | `{email, password}` (8–128 characters) → `{access_token}`; 409 if the email exists |
| POST | `/auth/login` | `{email, password}` → `{access_token}`; 401 on bad credentials; 429 after 5 failures in 15 minutes |
| GET | `/auth/me` | The signed-in account: `{email, created_at}` |
| POST | `/documents` | Multipart `file`: text PDF ≤ 10 MB and ≤ 50 pages → document metadata (201) |
| GET | `/documents` | The signed-in user's 50 newest documents |
| GET | `/documents/{id}` | Metadata for one of the user's documents |
| GET | `/documents/{id}/pages` | Extracted text by page |
| POST | `/documents/{id}/classify` | Classify again with the current model → `{label, label_name, confidence, low_confidence, recognised, scores, model_version, created_at}`; 422 if the document has too little text |
| GET | `/documents/search?q=&mode=keyword\|semantic\|hybrid&match=all\|any&limit=&document_id=` | Search over the user's documents, one result per page. `mode=keyword` (default) is full-text search; `semantic` ranks by embedding similarity (score is cosine similarity); `hybrid` merges both by reciprocal rank fusion. 503 if the embedding model is unavailable. Response: `{query, mode, match, results: [{chunk_id, document_id, filename, page_number, score, excerpt: [{text, match}]}]}`. In keyword mode, `all` (default) uses web-search syntax (`"phrase"`, `OR`, `-word`) and needs every word; `any` needs one and ranks by how well they match. 422 if the query has only common words |
| POST | `/questions` | Body `{question, document_id?}` (3 to 500 characters). Answers from the user's documents → `{question, status, answer, citations: [{number, chunk_id, document_id, filename, page_number, text}], provider, model, fallback_reason, prompt_version, questions_left_today}`. `status` is `answered` (written by the model, with `[n]` markers matching `citations`), `quoted` (the closest sentences, word for word; `fallback_reason` is `not_configured`, `rate_limited`, `model_error` or `uncited`) or `not_found` (`answer` is null). 404 for another user's `document_id`; 429 after the daily limit (`QUESTIONS_PER_DAY`, 20 by default, UTC days); 503 if the embedding model is unavailable. `answer` is plain text, never HTML |
| GET | `/models/document-type` | The served model's card: data, settings and test metrics |
| GET | `/documents/{id}/processing` | The latest job and up to 10 earlier runs (newest first) → `{current, history: [...]}`, each a job as described below |
| POST | `/documents/{id}/process` | Queue the document's background processing again (after a failure, or to use newer models) → the new job (202); 409 while a job is queued or running |
| DELETE | `/documents/{id}` | Deletes the document, its pages and the stored file (204) |

Upload errors: wrong extension or content type → 415; too large → 413; invalid, encrypted,
scanned or over-long PDF → 422. Documents owned by someone else → 404. Tokens expire after
12 hours.

Document responses include `classification` (the latest result, or `null`) and `processing`, the
latest background job: `status` is `queued`, `running`, `succeeded` or `failed`, with `attempts` and
`max_attempts`, `created_at`, `started_at`, `finished_at` and `run_after` (when a queued retry is due).
While a job runs, `step` is `chunking`, `classifying` or `embedding`, and during embedding
`progress_done` and `progress_total` count passages. An upload returns with the pages already extracted
and `processing.status` `queued`; search passages and the classification appear when the job succeeds.
Error details are not returned.
