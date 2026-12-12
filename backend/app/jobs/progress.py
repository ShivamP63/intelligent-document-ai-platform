"""What a running job tells the outside world, and how it is asked to stop.

Steps call report() as they go and checkpoint() between units of work. The queue sets the current
job before running its steps (see queue.process_next), so steps need no extra arguments.

Progress is written in its own short transaction, because the job's results are committed only at
the end: without that, nobody could see a job's progress until it had finished. Writes are
throttled to one every REPORT_EVERY seconds, plus every change of step.

A stop request (the API shutting down for a deploy) makes the next checkpoint() raise Interrupted.
The queue then puts the job straight back without counting the attempt, so the next process picks
it up at once instead of waiting for it to be treated as stale.
"""
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from sqlalchemy import update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from app.db import utcnow
from app.models import ProcessingJob

REPORT_EVERY = 1.5  # seconds
stop_requested = threading.Event()


class Interrupted(Exception):
    """The process is stopping; the job should be returned to the queue unchanged."""


@dataclass
class _Current:
    engine: Engine
    job_id: int
    step: str | None = None
    last_write: float = field(default=0.0)


_current: ContextVar[_Current | None] = ContextVar("current_job", default=None)


def start(engine: Engine, job_id: int):
    """Mark the job whose steps are about to run in this thread; returns a token for finish()."""
    return _current.set(_Current(engine, job_id))


def finish(token) -> None:
    _current.reset(token)


def checkpoint() -> None:
    if stop_requested.is_set():
        raise Interrupted("stop requested")


def report(step: str, done: int | None = None, total: int | None = None) -> None:
    current = _current.get()
    if current is None:
        return
    now = time.monotonic()
    if step == current.step and now - current.last_write < REPORT_EVERY and done != total:
        return
    current.step, current.last_write = step, now
    # SQLite test databases share a single connection, so a separate transaction would commit the
    # job's unfinished work too. Progress is only written on PostgreSQL (the tests for it use it).
    if current.engine.dialect.name != "postgresql":
        return
    with Session(current.engine) as db:
        db.execute(update(ProcessingJob).where(ProcessingJob.id == current.job_id)
                   .values(step=step, progress_done=done, progress_total=total, updated_at=utcnow()))
        db.commit()
