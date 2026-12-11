"""Keyword search over a user's chunks with PostgreSQL full-text search.

Queries use web-search syntax (quoted phrases, OR, -exclude) with English stemming. Results are
ranked by ts_rank_cd, keep the best chunk per page (overlapping chunks would otherwise repeat a
page), and carry a highlighted excerpt returned as plain-text segments rather than HTML.
"""
from dataclasses import dataclass
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.orm import Session

START, STOP = "\x02", "\x03"
HEADLINE_OPTIONS = f"StartSel={START}, StopSel={STOP}, MaxWords=40, MinWords=15, MaxFragments=2, FragmentDelimiter=\" … \""

_SEARCH = text("""
WITH q AS (SELECT websearch_to_tsquery('english', :query) AS query),
best_per_page AS (
    SELECT DISTINCT ON (c.document_id, c.page_number)
           c.id, c.document_id, c.page_number, c.chunk_index, c.text,
           ts_rank_cd(c.search_vector, q.query, 32) AS score
    FROM document_chunks c
    JOIN documents d ON d.id = c.document_id, q
    WHERE d.owner_id = :owner_id
      AND c.search_vector @@ q.query
      AND (CAST(:document_id AS uuid) IS NULL OR c.document_id = CAST(:document_id AS uuid))
    ORDER BY c.document_id, c.page_number, score DESC, c.chunk_index
)
SELECT b.id, b.document_id, d.original_filename, b.page_number, b.score,
       ts_headline('english', b.text, q.query, :options) AS headline
FROM best_per_page b JOIN documents d ON d.id = b.document_id, q
ORDER BY b.score DESC, d.created_at DESC, b.page_number
LIMIT :limit
""")


class EmptyQuery(ValueError):
    pass


@dataclass(frozen=True)
class Segment:
    text: str
    match: bool


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    document_id: UUID
    filename: str
    page_number: int
    score: float
    excerpt: list[Segment]


def segments(headline: str) -> list[Segment]:
    """Turn ts_headline output with control-character markers into plain-text segments."""
    parts, match, buffer = [], False, []
    for char in headline:
        if char in (START, STOP):
            if buffer:
                parts.append(Segment("".join(buffer), match))
                buffer = []
            match = char == START
        else:
            buffer.append(char)
    if buffer:
        parts.append(Segment("".join(buffer), match))
    return [Segment(" ".join(p.text.split()) if not p.match else p.text, p.match) if p.text.strip() else Segment(" ", False)
            for p in parts]


def keyword_search(db: Session, owner_id: UUID, query: str, limit: int = 10, document_id: UUID | None = None) -> list[Hit]:
    if not db.execute(text("SELECT numnode(websearch_to_tsquery('english', :q))"), {"q": query}).scalar():
        raise EmptyQuery("Search for at least one word that is not a common word like 'the' or 'and'.")
    rows = db.execute(_SEARCH, {"query": query, "owner_id": owner_id, "limit": limit,
                                "document_id": str(document_id) if document_id else None, "options": HEADLINE_OPTIONS})
    return [Hit(r.id, r.document_id, r.original_filename, r.page_number, round(float(r.score), 6), segments(r.headline))
            for r in rows]
