from __future__ import annotations
from datetime import datetime
from uuid import UUID
from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base, utcnow


class QuestionUsage(Base):
    """One question asked, for the daily limit and for operating the service.

    Deliberately holds no question or answer text: only who asked, when, how it was answered and what
    it cost in tokens.
    """
    __tablename__ = "question_usage"
    __table_args__ = (
        Index("ix_question_usage_user_created", "user_id", "created_at"),
        CheckConstraint("outcome IN ('answered', 'quoted', 'not_found')", name="ck_question_usage_outcome"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)  # answered, quoted or not_found
    provider: Mapped[str | None] = mapped_column(String(32))  # e.g. groq; None when no model was called
    model: Mapped[str | None] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    fallback_reason: Mapped[str | None] = mapped_column(String(32))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    top_score: Mapped[float | None] = mapped_column(Float)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
