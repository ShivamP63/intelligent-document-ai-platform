"""Background processing: the job queue, retries, failure and the worker thread."""
import threading
import time
from datetime import timedelta
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.db import utcnow
from app.jobs import progress, queue, steps
from app.jobs.worker import Worker
from app.ml.records import ensure_model_version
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


# ---- stopping cleanly, progress and status (M5) -----------------------------------------------

def stop_now(db, doc):
    """A step during which the API is asked to shut down."""
    progress.stop_requested.set()


def test_a_shutdown_returns_the_job_at_once_without_using_an_attempt(client, auth, monkeypatch):
    monkeypatch.setitem(steps.STEPS, "index", (steps.chunk, stop_now, steps.classify, steps.embed))
    doc = upload(client, auth)
    try:
        assert queue.process_next(client.engine)  # one job, as the worker's loop would before exiting
    finally:
        progress.stop_requested.clear()
    job = document(client, auth, doc["id"])["processing"]
    assert (job["status"], job["attempts"]) == ("queued", 0)  # back in the queue, attempt not counted
    with Session(client.engine) as db:
        assert db.scalars(select(DocumentChunk)).all() == []  # the interrupted run left nothing behind
        stored = db.scalar(select(ProcessingJob))
        assert stored.locked_at is None and stored.last_error is None
    monkeypatch.undo()
    assert run_jobs(client) == 1  # due immediately: no retry delay, no 30-minute stale wait
    job = document(client, auth, doc["id"])["processing"]
    assert (job["status"], job["attempts"]) == ("succeeded", 1)


def test_finished_jobs_record_when_they_started_and_ended(client, auth):
    doc = upload(client, auth)
    run_jobs(client)
    job = document(client, auth, doc["id"])["processing"]
    assert job["started_at"] and job["finished_at"] and job["finished_at"] >= job["started_at"]
    assert job["step"] is None  # cleared once done


def test_the_processing_endpoint_lists_the_current_job_and_earlier_runs(client, register, monkeypatch):
    _, alice = register()
    _, bob = register()
    monkeypatch.setitem(steps.STEPS, "index", (failing_step,))
    doc = upload(client, alice)
    for _ in range(3):
        make_due(client)
        run_jobs(client)
    monkeypatch.undo()
    client.post(f"/api/documents/{doc['id']}/process", headers=alice)
    run_jobs(client)
    body = client.get(f"/api/documents/{doc['id']}/processing", headers=alice).json()
    assert body["current"]["status"] == "succeeded"
    assert [j["status"] for j in body["history"]] == ["failed"]
    assert "disk on fire" not in str(body) and "last_error" not in str(body)
    assert client.get(f"/api/documents/{doc['id']}/processing", headers=bob).status_code == 404


def test_the_status_report_shows_counts_failures_and_durations(client, auth, monkeypatch):
    from app.jobs.status import report
    upload(client, auth, "good.pdf")
    run_jobs(client)
    monkeypatch.setitem(steps.STEPS, "index", (failing_step,))
    upload(client, auth, "bad.pdf")
    for _ in range(3):
        make_due(client)
        run_jobs(client)
    with Session(client.engine) as db:
        text = report(db)
    assert "succeeded 1" in text and "failed 1" in text and "Queue empty" in text
    assert "RuntimeError: disk on fire" in text  # operators see the internal error
    assert "duration median" in text and "per page" in text


def test_progress_is_visible_while_a_job_runs(pg_client, pg_register, monkeypatch):
    release = threading.Event()

    def wait_for_test(db, doc):
        assert release.wait(20)

    monkeypatch.setitem(steps.STEPS, "index", (steps.chunk, steps.classify, steps.embed, wait_for_test))
    # As in production, the model-version row already exists, so classifying commits nothing mid-job.
    with Session(pg_client.engine) as db:
        ensure_model_version(db)
    _, alice = pg_register()
    doc = upload(pg_client, alice)
    runner = threading.Thread(target=queue.process_next, args=(pg_client.engine,))
    runner.start()
    try:
        seen = None
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            seen = pg_client.get(f"/api/documents/{doc['id']}/processing", headers=alice).json()["current"]
            if seen["step"] == "embedding" and seen["progress_total"] and seen["progress_done"] == seen["progress_total"]:
                break
            time.sleep(0.05)
        assert seen["status"] == "running" and seen["started_at"]
        assert seen["step"] == "embedding" and seen["progress_done"] == seen["progress_total"] > 0
    finally:
        release.set()
        runner.join(20)
    done = document(pg_client, alice, doc["id"])["processing"]
    assert done["status"] == "succeeded"
    assert done["step"] is None  # cleared on success, though progress was written by another connection
    assert done["progress_done"] == done["progress_total"] > 0  # final counts are kept


def test_stopping_the_worker_mid_job_puts_the_job_back(pg_client, pg_register, monkeypatch):
    started = threading.Event()

    def long_step(db, doc):  # stands in for a long embedding run, which checks in between slices
        started.set()
        for _ in range(400):
            progress.checkpoint()
            time.sleep(0.05)

    monkeypatch.setitem(steps.STEPS, "index", (steps.chunk, long_step))
    _, alice = pg_register()
    worker = Worker(engine_factory=lambda: pg_client.engine, idle_seconds=0.1)
    worker.start()
    doc = upload(pg_client, alice)
    assert started.wait(20)
    began = time.monotonic()
    worker.stop()  # what the API does on shutdown
    assert time.monotonic() - began < 2  # well inside Docker's 10-second stop window
    assert not progress.stop_requested.is_set()  # cleared once the thread has exited
    job = document(pg_client, alice, doc["id"])["processing"]
    assert (job["status"], job["attempts"]) == ("queued", 0)
    with Session(pg_client.engine) as db:
        assert db.scalars(select(DocumentChunk)).all() == []
