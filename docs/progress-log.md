# Development progress

2026-10-29 — Implemented FastAPI PDF upload/validation/extraction, SQLAlchemy document/pages models, Alembic migration, and React library/page viewer.
2026-11-13 — Added complete local Docker Compose stack (PostgreSQL + FastAPI + React/Nginx), persistent database/file volumes, loopback-only ports, and generated-PDF Playwright browser test.
2026-11-13 — **M1 verified in GitHub Actions:** Python tests, PostgreSQL migration, frontend build, and full Docker browser upload/extraction/reload test all passed. [Passing CI run](https://github.com/ShivamP63/intelligent-document-ai-platform/actions/runs/43396677119).
2026-11-13 — v0.1.0 local-first milestone ready; no public upload service, authentication, classifier, semantic retrieval or RAG yet.

Next: TF-IDF/scikit-learn document classification with a reproducible labeled dataset and holdout evaluation; cloud storage and auth required before public upload deployment.
2026-11-13 — Public browser-only PDF extraction demo deployed to Vercel: https://intelligent-document-ai-demo.vercel.app . Demo processes PDFs in the visitor's browser and stores text locally; FastAPI/PostgreSQL remain local + CI-tested, not cloud-hosted. GitHub Login Connection on Vercel not set; live frontend was deployed manually from GitHub source (no automatic redeploy).
2026-12-10 — Foundations pass: CI repaired (tests had not been updated for authentication, and the local Docker stack had been replaced by the server's file); configuration now refuses a missing or weak JWT secret; server-side password length; sign-in throttling; API docs hidden in production; health reports version and database. Production moved to `deploy/compose.prod.yml` behind Caddy HTTPS, so the Vercel-to-API hop is encrypted. Deploys now run from GitHub Actions through an OIDC role and SSM (previously manual). Added swap and nightly PostgreSQL backups to S3.
