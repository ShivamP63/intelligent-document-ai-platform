# Roadmap

Releases are tagged only when their definition of done is met.

- [x] **M1: PDF library (v0.1.0).** Validated text-PDF upload, page extraction, PostgreSQL
  persistence, accounts with per-user libraries, React library and reader, CI, and a live
  deployment on Vercel + EC2.
- [x] **M2: Baseline classifier.** Public-domain Federal Register dataset (four document types,
  split by publication date), leakage audit, TF-IDF + logistic regression, held-out
  precision/recall/F1 and confusion matrix, versioned model with a model card, "not recognised"
  detection for unfamiliar documents, classification API and UI.
- [ ] **M3: Semantic search.** Page-linked chunks, embeddings, pgvector similarity search with
  source excerpts.
  - [x] Page-linked chunks (never crossing a page), keyword search with highlighted excerpts,
    and a retrieval evaluation set with known answer pages, scored for keyword search.
  - [x] Background processing for uploads (brought forward from M5, so embedding never slows uploads):
    a PostgreSQL job queue with retries, stale-job recovery and visible job state.
  - [ ] pgvector on the existing PostgreSQL container (needs approval: shared with the Java project).
    Image, staged switch script and CI rehearsal ready; production switch pending approval.
  - [ ] Local embeddings (BGE-small, ONNX Runtime), semantic and hybrid search, scored on the same set.
- [ ] **M4: Question answering with citations.** Retrieval-augmented answers that cite pages,
  with a small evaluation set for retrieval success and citation correctness.
- [ ] **M5: Pipeline reliability.** Background processing, retries, visible job state.
- [ ] **M6: Advanced ML.** Model comparison and experiment tracking.
