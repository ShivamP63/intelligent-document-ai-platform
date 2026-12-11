# Roadmap

Releases are tagged only when their definition of done is met.

- [x] **M1: PDF library (v0.1.0).** Validated text-PDF upload, page extraction, PostgreSQL
  persistence, accounts with per-user libraries, React library and reader, CI, and a live
  deployment on Vercel + EC2.
- [ ] **M2: Baseline classifier.** Licensed labeled dataset, TF-IDF + logistic regression,
  held-out precision/recall/F1 and confusion matrix, versioned model, classification API and UI.
- [ ] **M3: Semantic search.** Page-linked chunks, embeddings, pgvector similarity search with
  source excerpts.
- [ ] **M4: Question answering with citations.** Retrieval-augmented answers that cite pages,
  with a small evaluation set for retrieval success and citation correctness.
- [ ] **M5: Pipeline reliability.** Background processing, retries, visible job state.
- [ ] **M6: Advanced ML.** Model comparison and experiment tracking.
