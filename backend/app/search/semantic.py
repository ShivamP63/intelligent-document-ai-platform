"""Semantic search: the query's embedding against chunk embeddings with pgvector.

Cosine distance on unit vectors, best chunk per page, scoped to the user. Uses the model's partial
HNSW index where the planner chooses it (iterative scans keep results complete under the owner
filter). Excerpts reuse ts_headline, so words shared with the query are still highlighted.
"""
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from app.embeddings.bge import get_embedder
from app.embeddings.files import DIMENSIONS, NAME
from app.search.keyword import HEADLINE_OPTIONS, QUERIES, Hit, segments

CANDIDATES = 100  # nearest chunks considered before keeping the best one per page

# The model name and size are constants from app/embeddings/files.py, written into the SQL so it
# matches the partial index (bound parameters would stop PostgreSQL from using it).
_SEARCH = text(f"""
WITH nearest AS (
    SELECT c.id, c.document_id, c.page_number, c.chunk_index, c.text,
           (e.embedding::vector({DIMENSIONS})) <=> CAST(:vector AS vector({DIMENSIONS})) AS distance
    FROM chunk_embeddings e
    JOIN document_chunks c ON c.id = e.chunk_id
    JOIN documents d ON d.id = c.document_id
    WHERE e.model = '{NAME}' AND d.owner_id = :owner_id
      AND (CAST(:document_id AS uuid) IS NULL OR c.document_id = CAST(:document_id AS uuid))
    ORDER BY distance
    LIMIT {CANDIDATES}
),
best_per_page AS (
    SELECT DISTINCT ON (document_id, page_number) * FROM nearest
    ORDER BY document_id, page_number, distance, chunk_index
)
SELECT b.id, b.document_id, d.original_filename, b.page_number, b.distance,
       ts_headline('english', b.text, {QUERIES["any"]}, :options) AS headline
FROM best_per_page b JOIN documents d ON d.id = b.document_id
ORDER BY b.distance, b.page_number
LIMIT :limit
""")


def _prefer_complete_index_scans(db: Session) -> None:
    """pgvector 0.8+: keep scanning the HNSW index until enough rows pass the owner filter.

    Older pgvector (some development installs) lacks the setting; results are then exact anyway at
    small scale, because PostgreSQL scans the table. SET LOCAL survives releasing the savepoint.
    """
    try:
        with db.begin_nested():
            db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    except DBAPIError:
        pass


def semantic_search(db: Session, owner_id: UUID, query: str, limit: int = 10, document_id: UUID | None = None) -> list[Hit]:
    vector = get_embedder().embed_query(query)
    _prefer_complete_index_scans(db)
    rows = db.execute(_SEARCH, {"vector": str(vector), "owner_id": owner_id, "limit": limit, "query": query,
                                "document_id": str(document_id) if document_id else None, "options": HEADLINE_OPTIONS})
    # Score is cosine similarity (1 - distance), higher is closer.
    return [Hit(r.id, r.document_id, r.original_filename, r.page_number, round(1 - float(r.distance), 6), segments(r.headline))
            for r in rows]
