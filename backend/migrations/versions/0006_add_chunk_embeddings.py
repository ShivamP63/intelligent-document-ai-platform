"""pgvector embeddings per chunk and model; queue existing documents to be embedded.

Needs the vector extension in the server's image (deploy/postgres/Dockerfile).
"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table("chunk_embeddings",
        sa.Column("chunk_id", sa.Integer(), sa.ForeignKey("document_chunks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("model", sa.String(64), primary_key=True),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    # Approximate nearest-neighbour index for one model (cosine distance on unit vectors).
    op.execute("CREATE INDEX ix_chunk_embeddings_bge_small ON chunk_embeddings "
               "USING hnsw ((embedding::vector(384)) vector_cosine_ops) WHERE model = 'bge-small-en-v1.5'")
    # Documents uploaded before this migration get a processing job, which adds their embeddings
    # (and a classification if they lack one). The API's worker runs them after it starts.
    op.execute("""
        INSERT INTO processing_jobs (document_id, kind, status, attempts, max_attempts, run_after, created_at, updated_at)
        SELECT d.id, 'index', 'queued', 0, 3, now(), now(), now() FROM documents d
        WHERE NOT EXISTS (SELECT 1 FROM processing_jobs j WHERE j.document_id = d.id AND j.status IN ('queued', 'running'))
    """)


def downgrade():
    op.drop_table("chunk_embeddings")
    op.execute("DROP EXTENSION IF EXISTS vector")
