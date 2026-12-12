"""A small job queue in PostgreSQL: no extra service, and jobs survive restarts.

A job is claimed in its own short transaction (status running, attempts + 1), then its steps run
in a second transaction that also marks it succeeded, so a document's results and its job status
change together. A failure is retried with a growing delay until max_attempts, then marked failed.
A job left running by a crashed process is put back in the queue after STALE_AFTER. A job stopped
on purpose (the API shutting down for a deploy) goes straight back without using up an attempt.
"""
import logging
from datetime import timedelta
from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from app.db import utcnow
from app.jobs import progress, steps
from app.models import Document, ProcessingJob
from app.models.job import FAILED, QUEUED, RUNNING, SUCCEEDED

log = logging.getLogger(__name__)
RETRY_BASE = timedelta(seconds=15)
STALE_AFTER = timedelta(minutes=30)  # well above the longest job: a 50-page document's embeddings


class AlreadyQueued(Exception):
    pass


def enqueue(db: Session, document: Document, kind: str = "index") -> ProcessingJob:
    """Add a job for the document (the caller commits). Refuses while one is queued or running."""
    active = db.scalar(select(ProcessingJob.id).where(
        ProcessingJob.document_id == document.id, ProcessingJob.kind == kind,
        ProcessingJob.status.in_((QUEUED, RUNNING))))
    if active is not None:
        raise AlreadyQueued(f"document {document.id} already has a {kind} job in progress")
    job = ProcessingJob(kind=kind, status=QUEUED, run_after=utcnow())
    document.jobs.insert(0, job)
    return job


def claim(db: Session) -> int | None:
    now = utcnow()
    job = db.scalars(
        select(ProcessingJob)
        .where(ProcessingJob.status == QUEUED, ProcessingJob.run_after <= now)
        .order_by(ProcessingJob.run_after, ProcessingJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).first()
    if job is None:
        db.rollback()
        return None
    job.status, job.locked_at, job.attempts = RUNNING, now, job.attempts + 1
    job.started_at, job.step, job.progress_done, job.progress_total = now, None, None, None
    db.commit()
    return job.id


def requeue_stale(db: Session) -> int:
    """Put back jobs whose worker died mid-run; the attempt they used still counts."""
    result = db.execute(update(ProcessingJob)
                        .where(ProcessingJob.status == RUNNING, ProcessingJob.locked_at < utcnow() - STALE_AFTER)
                        .values(status=QUEUED, locked_at=None, run_after=utcnow(), updated_at=utcnow()))
    db.commit()
    return result.rowcount or 0


def process_next(engine: Engine) -> bool:
    """Run one due job. Returns False when there was nothing to do."""
    with Session(engine) as db:
        job_id = claim(db)
    if job_id is None:
        return False
    with Session(engine) as db:
        job = db.get(ProcessingJob, job_id)
        token = progress.start(engine, job_id)
        try:
            for step in steps.STEPS[job.kind]:
                progress.checkpoint()
                step(db, job.document)
            job.status, job.finished_at, job.locked_at, job.last_error = SUCCEEDED, utcnow(), None, None
            job.step = None
            # Progress was written by other connections, so this session may still hold step as None
            # and would skip the column as unchanged; mark it so the UPDATE always clears it.
            flag_modified(job, "step")
            db.commit()
            log.info("job %s (%s) for document %s succeeded in %.1f s", job_id, job.kind, job.document_id,
                     (job.finished_at - job.started_at).total_seconds() if job.started_at else -1)
        except progress.Interrupted:
            db.rollback()
            job = db.get(ProcessingJob, job_id)
            if job is not None:
                job.status, job.attempts, job.locked_at, job.run_after = QUEUED, job.attempts - 1, None, utcnow()
                job.step = job.progress_done = job.progress_total = None
                db.commit()
                log.warning("job %s interrupted by shutdown; returned to the queue", job_id)
        except Exception as error:
            db.rollback()
            log.exception("job %s failed", job_id)
            job = db.get(ProcessingJob, job_id)
            if job is None:  # the document was deleted while it ran
                return True
            job.last_error = f"{type(error).__name__}: {error}"[:2000]
            job.locked_at = None
            if job.attempts >= job.max_attempts:
                job.status, job.finished_at = FAILED, utcnow()
            else:
                job.status, job.run_after = QUEUED, utcnow() + RETRY_BASE * 2 ** (job.attempts - 1)
            db.commit()
        finally:
            progress.finish(token)
    return True
