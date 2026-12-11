"""Hybrid search: keyword (any word) and semantic results merged by reciprocal rank fusion.

Each page scores the sum of 1 / (K + rank) over the lists it appears in, so a page found by both
methods rises, and neither method's raw scores (which are not comparable) are mixed. K = 60 is the
value from the original RRF paper. The excerpt comes from the keyword hit when there is one, since
it highlights the matching words.
"""
from uuid import UUID
from sqlalchemy.orm import Session
from app.search.keyword import EmptyQuery, Hit, keyword_search
from app.search.semantic import semantic_search

K = 60
CANDIDATES = 50


def hybrid_search(db: Session, owner_id: UUID, query: str, limit: int = 10, document_id: UUID | None = None) -> list[Hit]:
    try:
        keyword = keyword_search(db, owner_id, query, limit=CANDIDATES, document_id=document_id, match="any")
    except EmptyQuery:  # only common words: meaning can still match
        keyword = []
    semantic = semantic_search(db, owner_id, query, limit=CANDIDATES, document_id=document_id)
    scores: dict[tuple, float] = {}
    hits: dict[tuple, Hit] = {}
    for results in (keyword, semantic):
        for rank, hit in enumerate(results, start=1):
            key = (hit.document_id, hit.page_number)
            scores[key] = scores.get(key, 0.0) + 1 / (K + rank)
            hits.setdefault(key, hit)  # keyword first, so its highlighted excerpt is kept
    ranked = sorted(scores, key=lambda key: -scores[key])[:limit]
    return [Hit(hits[k].chunk_id, hits[k].document_id, hits[k].filename, hits[k].page_number, round(scores[k], 6),
                hits[k].excerpt) for k in ranked]
