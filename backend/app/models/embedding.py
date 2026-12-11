from __future__ import annotations
from datetime import datetime
from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base, utcnow


class ChunkEmbedding(Base):
    """A chunk's vector from one embedding model.

    The column has no fixed size and every row names its model, so a second model can be stored
    and compared beside the first. Each model gets its own partial HNSW index on
    (embedding::vector(<dims>)) WHERE model = '<name>' (migration 0006 for bge-small-en-v1.5).
    """
    __tablename__ = "chunk_embeddings"

    chunk_id: Mapped[int] = mapped_column(Integer, ForeignKey("document_chunks.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(64), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
