from __future__ import annotations
from datetime import datetime
from uuid import UUID
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db import Base, utcnow

QUEUED, RUNNING, SUCCEEDED, FAILED = "queued", "running", "succeeded", "failed"


class ProcessingJob(Base):
    """One run of a document's background processing, kept as a record of what happened.

    The queue is this table: a worker claims the oldest due queued job with
    SELECT ... FOR UPDATE SKIP LOCKED, so several workers never take the same job.
    """
    __tablename__ = "processing_jobs"
    __table_args__ = (
        Index("ix_processing_jobs_due", "status", "run_after"),
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="ck_processing_jobs_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="index")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=QUEUED)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)  # for operators; never sent to users
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Progress of the current run, written in its own short transaction so others can see it mid-job.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    step: Mapped[str | None] = mapped_column(String(32))  # chunking, classifying or embedding
    progress_done: Mapped[int | None] = mapped_column(Integer)
    progress_total: Mapped[int | None] = mapped_column(Integer)

    document = relationship("Document", back_populates="jobs")
