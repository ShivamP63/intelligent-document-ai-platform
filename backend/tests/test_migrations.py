"""Migrations that move data, run against real PostgreSQL."""
import os
from uuid import uuid4
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from conftest import BACKEND


def alembic(url: str, action: str, revision: str) -> None:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "migrations"))
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def test_0004_chunks_documents_uploaded_before_it(postgres_url):
    engine = create_engine(postgres_url)
    with engine.begin() as db:
        db.execute(text("TRUNCATE users, documents, model_versions RESTART IDENTITY CASCADE"))
    alembic(postgres_url, "downgrade", "0003")
    try:
        user, doc = uuid4(), uuid4()
        with engine.begin() as db:
            db.execute(text("INSERT INTO users (id, email, password_hash, created_at) VALUES (:id, 'old@example.com', 'x', now())"), {"id": user})
            db.execute(text("INSERT INTO documents (id, owner_id, original_filename, stored_filename, content_type, size_bytes, "
                            "page_count, status, created_at) VALUES (:id, :owner, 'old.pdf', 'old.pdf', 'application/pdf', 10, 2, "
                            "'PROCESSED', now())"), {"id": doc, "owner": user})
            for n, page in enumerate(["First page about ozone monitoring.", "Second page about fisheries."], start=1):
                db.execute(text("INSERT INTO document_pages (document_id, page_number, extracted_text) VALUES (:d, :n, :t)"),
                           {"d": doc, "n": n, "t": page})
    finally:
        alembic(postgres_url, "upgrade", "head")
    with engine.connect() as db:
        rows = db.execute(text("SELECT page_number, chunk_index, text FROM document_chunks WHERE document_id = :d ORDER BY chunk_index"),
                          {"d": doc}).all()
        assert [tuple(r) for r in rows] == [(1, 0, "First page about ozone monitoring."), (2, 1, "Second page about fisheries.")]
        found = db.execute(text("SELECT page_number FROM document_chunks WHERE search_vector @@ websearch_to_tsquery('english', 'ozone')")).scalars().all()
        assert found == [1]
    engine.dispose()


def test_0006_queues_existing_documents_to_be_embedded(postgres_url):
    engine = create_engine(postgres_url)
    with engine.begin() as db:
        db.execute(text("TRUNCATE users, documents, model_versions RESTART IDENTITY CASCADE"))
    alembic(postgres_url, "downgrade", "0005")
    try:
        user, doc = uuid4(), uuid4()
        with engine.begin() as db:
            db.execute(text("INSERT INTO users (id, email, password_hash, created_at) VALUES (:id, 'old@example.com', 'x', now())"), {"id": user})
            db.execute(text("INSERT INTO documents (id, owner_id, original_filename, stored_filename, content_type, size_bytes, "
                            "page_count, status, created_at) VALUES (:id, :owner, 'old.pdf', 'old.pdf', 'application/pdf', 10, 1, "
                            "'PROCESSED', now())"), {"id": doc, "owner": user})
    finally:
        alembic(postgres_url, "upgrade", "head")
    with engine.connect() as db:
        jobs = db.execute(text("SELECT kind, status FROM processing_jobs WHERE document_id = :d"), {"d": doc}).all()
        assert [tuple(j) for j in jobs] == [("index", "queued")]
        assert db.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_chunk_embeddings_bge_small'")).scalar() == 1
    engine.dispose()
