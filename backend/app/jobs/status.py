"""Print the state of the background job queue, for operators.

    python -m app.jobs.status            # inside the API container: docker exec docai-api-1 python -m app.jobs.status
    python -m app.jobs.status --days 30  # measure job durations over a longer window

Shows how many jobs are in each state, how long the oldest queued job has waited, what is running
now and how far along it is, recent failures with their internal error (never shown to users), and
measured durations of finished jobs. Read-only: it changes nothing.
"""
import argparse
import statistics
from datetime import timedelta
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.db import get_engine, utcnow
from app.models import Document, ProcessingJob
from app.models.job import FAILED, QUEUED, RUNNING, SUCCEEDED


def _age(delta: timedelta) -> str:
    seconds = int(delta.total_seconds())
    return f"{seconds // 3600}h {seconds % 3600 // 60}m" if seconds >= 3600 else f"{seconds // 60}m {seconds % 60}s"


def _aware(value):
    """SQLite returns naive datetimes; PostgreSQL returns aware ones (UTC)."""
    from datetime import timezone
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


def report(db: Session, days: int = 7) -> str:
    now = utcnow()
    lines = []
    counts = dict(db.execute(select(ProcessingJob.status, func.count()).group_by(ProcessingJob.status)).all())
    lines.append("Jobs by state: " + ", ".join(f"{s} {counts.get(s, 0)}" for s in (QUEUED, RUNNING, SUCCEEDED, FAILED)))

    oldest = db.scalar(select(func.min(ProcessingJob.created_at)).where(ProcessingJob.status == QUEUED))
    lines.append(f"Oldest queued job waiting: {_age(now - _aware(oldest))}" if oldest else "Queue empty")

    running = db.execute(select(ProcessingJob, Document.page_count).join(Document)
                         .where(ProcessingJob.status == RUNNING).order_by(ProcessingJob.id)).all()
    for job, pages in running:
        where = job.step or "starting"
        if job.progress_total:
            where += f" {job.progress_done}/{job.progress_total}"
        started = f", running {_age(now - _aware(job.started_at))}" if job.started_at else ""
        lines.append(f"Running: job {job.id} ({pages} pages), attempt {job.attempts}/{job.max_attempts}, {where}{started}")

    since = now - timedelta(days=days)
    failed = db.scalars(select(ProcessingJob).where(ProcessingJob.status == FAILED, ProcessingJob.finished_at >= since)
                        .order_by(ProcessingJob.finished_at.desc()).limit(10)).all()
    lines.append(f"Failed in the last {days} days: {len(failed)}")
    for job in failed:
        lines.append(f"  job {job.id} at {_aware(job.finished_at):%Y-%m-%d %H:%M} UTC: {(job.last_error or '')[:200]}")

    done = db.execute(select(ProcessingJob.started_at, ProcessingJob.finished_at, Document.page_count).join(Document)
                      .where(ProcessingJob.status == SUCCEEDED, ProcessingJob.finished_at >= since,
                             ProcessingJob.started_at.is_not(None))).all()
    if done:
        seconds = sorted((_aware(f) - _aware(s)).total_seconds() for s, f, _ in done)
        per_page = sorted((_aware(f) - _aware(s)).total_seconds() / max(p, 1) for s, f, p in done)
        p95 = seconds[min(len(seconds) - 1, round(0.95 * (len(seconds) - 1)))]
        lines.append(f"Succeeded in the last {days} days: {len(done)}; duration median {statistics.median(seconds):.1f} s, "
                     f"p95 {p95:.1f} s, max {seconds[-1]:.1f} s; median {statistics.median(per_page):.2f} s per page")
    else:
        lines.append(f"No timed jobs finished in the last {days} days (durations are recorded from migration 0008 on)")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    with Session(get_engine()) as db:
        print(report(db, args.days))


if __name__ == "__main__":
    main()
