"""Runs queued jobs in a background thread of the API process.

One thread is enough at this scale and needs no extra container or memory; because the queue is
in PostgreSQL with SKIP LOCKED, it can later move to its own process without changing the jobs.
Uploads call notify() so a new job starts at once instead of at the next poll.
"""
import logging
import threading
import time
from app.db import get_engine
from app.jobs import progress
from app.jobs.queue import process_next, requeue_stale

log = logging.getLogger(__name__)
IDLE_SECONDS = 5.0
STALE_CHECK_SECONDS = 60.0


class Worker:
    def __init__(self, engine_factory=get_engine, idle_seconds: float = IDLE_SECONDS):
        self._engine_factory = engine_factory
        self._idle_seconds = idle_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        progress.stop_requested.clear()
        self._thread = threading.Thread(target=self._run, name="job-worker", daemon=True)
        self._thread.start()

    def notify(self) -> None:
        self._wake.set()

    def stop(self, timeout: float = 8.0) -> None:  # inside Docker's 10-second stop window
        """Ask a running job to stop at its next checkpoint (it goes back to the queue), then wait."""
        progress.stop_requested.set()
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)
            if self._thread.is_alive():
                log.warning("job worker did not stop within %.0f s", timeout)
                return  # leave the stop request set: the thread must not start another job
        progress.stop_requested.clear()

    def _run(self) -> None:
        engine = self._engine_factory()
        next_stale_check = 0.0
        while not self._stop.is_set():
            worked = False
            try:
                if time.monotonic() >= next_stale_check:
                    if requeued := requeue_stale_jobs(engine):
                        log.warning("requeued %d stale jobs", requeued)
                    next_stale_check = time.monotonic() + STALE_CHECK_SECONDS
                worked = process_next(engine)
            except Exception:  # e.g. the database is briefly unavailable; keep the thread alive
                log.exception("job worker loop error")
            if not worked:
                self._wake.wait(self._idle_seconds)
                self._wake.clear()


def requeue_stale_jobs(engine) -> int:
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        return requeue_stale(db)


_worker: Worker | None = None


def start_worker() -> None:
    global _worker
    _worker = Worker()
    _worker.start()


def stop_worker() -> None:
    global _worker
    if _worker:
        _worker.stop()
        _worker = None


def notify_worker() -> None:
    if _worker:
        _worker.notify()
