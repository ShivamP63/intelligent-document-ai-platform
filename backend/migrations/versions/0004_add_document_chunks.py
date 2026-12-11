"""Add page-linked document chunks with PostgreSQL full-text search, and chunk existing documents."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("document_chunks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("chunker_version", sa.String(32), nullable=False),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_position"),
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE document_chunks ADD COLUMN search_vector tsvector "
                   "GENERATED ALWAYS AS (to_tsvector('english', text)) STORED")
        op.execute("CREATE INDEX ix_document_chunks_search_vector ON document_chunks USING gin (search_vector)")

    # Chunk documents uploaded before this migration, with the same code uploads use.
    from app.processing.chunking import CHUNKER_VERSION, chunk_pages
    bind = op.get_bind()
    pages = sa.table("document_pages", sa.column("document_id", sa.Uuid()), sa.column("page_number", sa.Integer()),
                     sa.column("extracted_text", sa.Text()))
    chunks = sa.table("document_chunks", *(sa.column(name) for name in
                      ("document_id", "page_number", "chunk_index", "char_start", "char_end", "text", "chunker_version")))
    by_document: dict = {}
    for row in bind.execute(sa.select(pages).order_by(pages.c.document_id, pages.c.page_number)):
        by_document.setdefault(row.document_id, []).append(row.extracted_text)
    for document_id, texts in by_document.items():
        rows = [{"document_id": document_id, "page_number": c.page_number, "chunk_index": c.chunk_index,
                 "char_start": c.char_start, "char_end": c.char_end, "text": c.text, "chunker_version": CHUNKER_VERSION}
                for c in chunk_pages(texts)]
        if rows:
            op.bulk_insert(chunks, rows)


def downgrade():
    op.drop_table("document_chunks")
