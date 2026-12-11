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
| GET | `/documents/search?q=&match=all\|any&limit=&document_id=` | Keyword search over the user's documents, one result per page: `{query, mode, match, results: [{chunk_id, document_id, filename, page_number, score, excerpt: [{text, match}]}]}`. `all` (default) uses web-search syntax (`"phrase"`, `OR`, `-word`) and needs every word; `any` needs one and ranks by how well they match. 422 if the query has only common words |
| GET | `/models/document-type` | The served model's card: data, settings and test metrics |
| DELETE | `/documents/{id}` | Deletes the document, its pages and the stored file (204) |

Upload errors: wrong extension or content type → 415; too large → 413; invalid, encrypted,
scanned or over-long PDF → 422. Documents owned by someone else → 404. Tokens expire after
12 hours.

Document responses include `classification` (the latest result, or `null`). Uploads are
classified automatically; a classifier failure leaves `classification` empty without failing the upload.

Planned: keyword and semantic search, and `POST /questions` for cited answers.
