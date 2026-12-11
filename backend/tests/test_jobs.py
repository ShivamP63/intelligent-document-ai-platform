"""Background processing: the job queue, retries, failure and the worker thread."""
import threading
import time
from datetime import timedelta
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.db import utcnow
from app.jobs import queue, steps
from app.jobs.worker import Worker
from app.models import DocumentChunk, ProcessingJob
from conftest import run_jobs
from test_classification import PROPOSED_RULE, text_pdf


def upload(client, headers, name="proposal.pdf"):
    response = client.post("/api/documents", headers=headers, files={"file": (name, text_pdf(PROPOSED_RULE), "application/pdf")})
    assert response.status_code == 201, response.text
    return response.json()


def document(client, headers, doc_id):
    return client.get(f"/api/documents/{doc_id}", headers=headers).json()


def make_due(client):
    """Skip the retry delay instead of waiting for it."""
    with Session(client.engine) as db:
        db.execute(update(ProcessingJob).values(run_after=utcnow() - timedelta(hours=1)))
        db.commit()


def failing_step(db, doc):
    raise RuntimeError("disk on fire")


def test_upload_returns_at_once_and_the_job_indexes_the_document(client, auth):
    doc = upload(client, auth)
    assert doc["processing"]["status"] == "queued"
    assert client.get(f"/api/documents/{doc['id']}/pages", headers=auth).json()[0]["extracted_text"]  # readable now
    with Session(client.engine) as db:
        assert db.scalars(select(DocumentChunk)).all() == []
    assert run_jobs(client) == 1
    done = document(client, auth, doc["id"])
    assert done["processing"]["status"] == "succeeded"
    assert done["processing"]["attempts"] == 1 and done["processing"]["finished_at"]
    assert done["classification"] is not None
    with Session(client.engine) as db:
        assert db.scalars(select(DocumentChunk)).all()
    assert run_jobs(client) == 0  # nothing left


def test_failures_are_retried_with_a_delay_then_marked_failed(client, auth, monkeypatch):
    monkeypatch.setitem(steps.STEPS, "index", (failing_step,))
    doc = upload(client, auth)
    assert run_jobs(client) == 1
    job = document(client, auth, doc["id"])["processing"]
    assert (job["status"], job["attempts"]) == ("queued", 1)
    assert run_jobs(client) == 0  # not due yet: the retry waits
    for attempt in (2, 3):
        make_due(client)
        assert run_jobs(client) == 1
    job = document(client, auth, doc["id"])["processing"]
    assert (job["status"], job["attempts"], job["max_attempts"]) == ("failed", 3, 3)
    assert "error" not in str(job) and "disk on fire" not in str(job)  # internals are not shown to users
    with Session(client.engine) as db:
        assert db.scalar(select(ProcessingJob.last_error)) == "RuntimeError: disk on fire"  # kept for operators


def test_a_failed_document_can_be_processed_again(client, auth, monkeypatch):
    monkeypatch.setitem(steps.STEPS, "index", (failing_step,))
    doc = upload(client, auth)
    for _ in range(3):
        make_due(client)
        run_jobs(client)
    assert document(client, auth, doc["id"])["processing"]["status"] == "failed"
    monkeypatch.undo()
    response = client.post(f"/api/documents/{doc['id']}/process", headers=auth)
    assert response.status_code == 202
    assert (response.json()["status"], response.json()["attempts"]) == ("queued", 0)
    assert client.post(f"/api/documents/{doc['id']}/process", headers=auth).status_code == 409  # one at a time
    assert run_jobs(client) == 1
    assert document(client, auth, doc["id"])["processing"]["status"] == "succeeded"


def test_processing_is_scoped_to_the_owner(client, register):
    _, alice = register()
    _, bob = register()
    doc = upload(client, alice)
    assert client.post(f"/api/documents/{doc['id']}/process", headers=bob).status_code == 404


def test_a_failing_step_leaves_no_partial_results(client, auth, monkeypatch):
    monkeypatch.setitem(steps.STEPS, "index", (steps.chunk, failing_step))
    upload(client, auth)
    run_jobs(client)
    with Session(client.engine) as db:
        assert db.scalars(select(DocumentChunk)).all() == []  # the chunk step was rolled back


def test_running_the_job_again_replaces_chunks_instead_of_duplicating(client, auth):
    doc = upload(client, auth)
    run_jobs(client)
    with Session(client.engine) as db:
        first = len(db.scalars(select(DocumentChunk)).all())
    client.post(f"/api/documents/{doc['id']}/process", headers=auth)
    run_jobs(client)
    with Session(client.engine) as db:
        assert len(db.scalars(select(DocumentChunk)).all()) == first


def test_a_job_left_running_by_a_crashed_worker_is_requeued(client, auth):
    doc = upload(client, auth)
    with Session(client.engine) as db:
        assert queue.claim(db) is not None  # a worker took it ... and died
        assert queue.requeue_stale(db) == 0  # still recent
        db.execute(update(ProcessingJob).values(locked_at=utcnow() - timedelta(hours=1)))
        db.commit()
        assert queue.requeue_stale(db) == 1
    assert document(client, auth, doc["id"])["processing"]["status"] == "queued"
    assert run_jobs(client) == 1
    job = document(client, auth, doc["id"])["processing"]
    assert (job["status"], job["attempts"]) == ("succeeded", 2)


def test_deleting_a_document_removes_its_jobs(client, auth):
    doc = upload(client, auth)
    assert client.delete(f"/api/documents/{doc['id']}", headers=auth).status_code == 204
    assert run_jobs(client) == 0


# ---- real PostgreSQL --------------------------------------------------------------------------

def test_workers_never_claim_the_same_job(pg_client, pg_register):
    _, alice = pg_register()
    upload(pg_client, alice, "a.pdf"), upload(pg_client, alice, "b.pdf")
    with Session(pg_client.engine) as holder, Session(pg_client.engine) as other:
        locked = holder.scalars(select(ProcessingJob).order_by(ProcessingJob.id).limit(1)
                                .with_for_update(skip_locked=True)).first()  # a worker mid-claim
        claimed = queue.claim(other)
        assert claimed is not None and claimed != locked.id
        assert queue.claim(other) is None  # the locked one is skipped, not waited for
        holder.rollback()


def test_the_worker_thread_processes_uploads_by_itself(pg_client, pg_register):
    _, alice = pg_register()
    worker = Worker(engine_factory=lambda: pg_client.engine, idle_seconds=0.1)
    worker.start()
    try:
        doc = upload(pg_client, alice)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and document(pg_client, alice, doc["id"])["processing"]["status"] != "succeeded":
            time.sleep(0.1)
        done = document(pg_client, alice, doc["id"])
        assert done["processing"]["status"] == "succeeded"
        assert done["classification"] is not None
        hits = pg_client.get("/api/documents/search", headers=alice, params={"q": "comments"}).json()["results"]
        assert hits and hits[0]["document_id"] == doc["id"]
    finally:
        worker.stop()
    assert not any(t.name == "job-worker" and t.is_alive() for t in threading.enumerate())
