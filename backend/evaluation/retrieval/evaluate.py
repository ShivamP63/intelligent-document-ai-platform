"""Measure retrieval on real Federal Register PDFs with hand-written questions whose answer page is known.

    python -m evaluation.retrieval.evaluate --database-url postgresql+psycopg://.../docai_eval

The same question set scores every retrieval method this project adds (keyword now, then semantic
and hybrid search, then the pages M4's answers cite), so each change is compared on equal terms.

Steps: download the corpus PDFs (verified by SHA-256) into the training cache; extract pages and
chunk them with the app's own code; check that every question's evidence phrase really is on its
labelled page (pages of the same document that also contain it count as correct too); load the
corpus into an empty PostgreSQL database for one evaluation user; run each method and record the
rank of the first correct (document, page). Writes results/<method>.json for keyword, semantic
and hybrid search (embeddings are computed with the app's own model and job step).

The database must be one you can wipe: the script refuses to run if it holds any other user.
"""
import argparse
import csv
import hashlib
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
PDF_CACHE = BACKEND / "training" / ".cache" / "pdf"
EVAL_EMAIL = "retrieval-evaluation@example.invalid"
MIGRATION_OWNER = "migration-owner@localhost"  # placeholder (no login) created by migration 0002
K_VALUES = (1, 3, 5, 10)


def normalise(text: str) -> str:
    return " ".join(text.split())


def load_corpus() -> list[dict]:
    with open(HERE / "corpus.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_questions() -> list[dict]:
    with open(HERE / "questions.jsonl", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def fetch_pdfs(corpus: list[dict]) -> dict[str, bytes]:
    from training.fetch_dataset import get

    PDF_CACHE.mkdir(parents=True, exist_ok=True)
    pdfs = {}
    for row in corpus:
        path = PDF_CACHE / f"{row['document_number']}.pdf"
        if not path.exists():
            path.write_bytes(get(row["pdf_url"]))
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["pdf_sha256"]:
            sys.exit(f"{path.name} does not match its SHA-256 in corpus.csv; delete it to download it again")
        pdfs[row["document_number"]] = data
    return pdfs


def check_questions(questions: list[dict], pages: dict[str, list[str]]) -> None:
    """Refuse to evaluate if an answer label is wrong; record every page that holds the evidence."""
    ids = [q["id"] for q in questions]
    if len(ids) != len(set(ids)):
        sys.exit("duplicate question ids")
    for q in questions:
        document = pages.get(q["document"])
        if document is None:
            sys.exit(f"{q['id']}: document {q['document']} is not in corpus.csv")
        evidence = normalise(q["evidence"])
        holding = [n for n, text in enumerate(document, start=1) if evidence in normalise(text)]
        if q["page"] not in holding:
            sys.exit(f"{q['id']}: evidence not found on page {q['page']} of {q['document']} (found on {holding or 'no page'})")
        q["correct_pages"] = holding


def load_database(url: str, pages: dict[str, list[str]], sizes: dict[str, int]):
    """Migrate, check the database is safe to wipe, and load the corpus for the evaluation user."""
    os.environ["DATABASE_URL"] = url
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, delete, select
    from sqlalchemy.orm import Session

    from app.models import Document, DocumentChunk, DocumentPage, User
    from app.processing.chunking import CHUNKER_VERSION, chunk_pages

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "head")

    engine = create_engine(url)
    with Session(engine) as db:
        others = db.scalars(select(User.email).where(User.email.not_in([EVAL_EMAIL, MIGRATION_OWNER])).limit(3)).all()
        if others:
            sys.exit("refusing to use a database that holds other users; give an empty database")
        db.execute(delete(User).where(User.email == EVAL_EMAIL))  # cascades to its documents
        user = User(email=EVAL_EMAIL, password_hash="not-a-login")
        db.add(user)
        db.flush()
        ids = {}
        for number, texts in pages.items():
            document = Document(owner_id=user.id, original_filename=f"{number}.pdf", stored_filename=uuid4().hex,
                                content_type="application/pdf", size_bytes=sizes[number], page_count=len(texts))
            document.pages = [DocumentPage(page_number=n, extracted_text=t) for n, t in enumerate(texts, start=1)]
            document.chunks = [DocumentChunk(page_number=c.page_number, chunk_index=c.chunk_index, char_start=c.char_start,
                                             char_end=c.char_end, text=c.text, chunker_version=CHUNKER_VERSION)
                               for c in chunk_pages(texts)]
            db.add(document)
            db.flush()
            ids[document.id] = number
        db.commit()
        chunk_count = db.query(DocumentChunk).join(Document).filter(Document.owner_id == user.id).count()

        # Embed with the same step the background job runs.
        from app.jobs.steps import embed
        started = time.perf_counter()
        for document in db.scalars(select(Document).where(Document.owner_id == user.id)).all():
            embed(db, document)
        db.commit()
        embed_seconds = round(time.perf_counter() - started, 1)
        return engine, user.id, ids, chunk_count, embed_seconds


def score(ranks: list[int | None]) -> dict:
    n = len(ranks)
    result = {f"hit@{k}": round(sum(1 for r in ranks if r and r <= k) / n, 4) for k in K_VALUES}
    result["mrr@10"] = round(sum(1 / r for r in ranks if r) / n, 4)
    result["questions"] = n
    return result


def rank_of(hits, ids, q):
    return next((i for i, h in enumerate(hits, start=1)
                 if ids[h.document_id] == q["document"] and h.page_number in q["correct_pages"]), None)


def summarise(rows, questions) -> dict:
    return {
        "overall": score([r["rank"] for r in rows]),
        "by_style": {style: score([r["rank"] for r in rows if r["style"] == style])
                     for style in sorted({q["style"] for q in questions})},
        "no_results": sum(1 for r in rows if r["results"] == 0),
        "questions": rows,
    }


def evaluate_with(search, engine, user_id, ids, questions) -> dict:
    from sqlalchemy.orm import Session
    rows = []
    with Session(engine) as db:
        for q in questions:
            hits = search(db, user_id, q["question"], limit=10)
            db.rollback()  # end each query's transaction (and its SET LOCAL)
            rows.append({"id": q["id"], "style": q["style"], "rank": rank_of(hits, ids, q), "results": len(hits),
                         "top": [f"{ids[h.document_id]} p{h.page_number}" for h in hits[:3]]})
    return summarise(rows, questions)


def evaluate_keyword(engine, user_id, ids, questions) -> dict:
    from sqlalchemy.orm import Session
    from app.search.keyword import EmptyQuery, keyword_search

    report = {}
    with Session(engine) as db:
        for match in ("all", "any"):
            rows = []
            for q in questions:
                try:
                    hits = keyword_search(db, user_id, q["question"], limit=10, match=match)
                except EmptyQuery:
                    hits = []
                rank = rank_of(hits, ids, q)
                rows.append({"id": q["id"], "style": q["style"], "rank": rank, "results": len(hits),
                             "top": [f"{ids[h.document_id]} p{h.page_number}" for h in hits[:3]]})
            report[match] = summarise(rows, questions)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("EVAL_DATABASE_URL"),
                        help="an empty PostgreSQL database (or EVAL_DATABASE_URL)")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("give --database-url or set EVAL_DATABASE_URL")

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # font warnings on government PDFs; text is unaffected
    from app.processing.pdf import extract_pages

    corpus, questions = load_corpus(), load_questions()
    pdfs = fetch_pdfs(corpus)
    pages = {number: extract_pages(data) for number, data in pdfs.items()}
    check_questions(questions, pages)
    engine, user_id, ids, chunk_count, embed_seconds = load_database(args.database_url, pages, {n: len(d) for n, d in pdfs.items()})

    from app.embeddings.files import NAME, REVISION
    from app.search.hybrid import hybrid_search
    from app.search.semantic import semantic_search

    common = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": {"documents": len(pages), "pages": sum(map(len, pages.values())), "chunks": chunk_count,
                   "corpus_sha256": hashlib.sha256((HERE / "corpus.csv").read_bytes()).hexdigest()},
        "question_set": {"questions": len(questions),
                         "sha256": hashlib.sha256((HERE / "questions.jsonl").read_bytes()).hexdigest()},
        "correct_if": "the result's document and page hold the question's evidence phrase",
    }
    embedding = {"model": NAME, "revision": REVISION, "seconds_to_embed_corpus": embed_seconds}
    reports = {
        "keyword": {"method": "keyword (PostgreSQL full-text search, English stemming, ts_rank_cd, best chunk per page)",
                    **common, "modes": evaluate_keyword(engine, user_id, ids, questions)},
        "semantic": {"method": "semantic (cosine distance between query and chunk embeddings, pgvector, best chunk per page)",
                     **common, "embedding": embedding,
                     "modes": {"semantic": evaluate_with(semantic_search, engine, user_id, ids, questions)}},
        "hybrid": {"method": "hybrid (keyword any-word and semantic, reciprocal rank fusion with k = 60)",
                   **common, "embedding": embedding,
                   "modes": {"hybrid": evaluate_with(hybrid_search, engine, user_id, ids, questions)}},
    }
    engine.dispose()
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    for name, report in reports.items():
        (out_dir / f"{name}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"{len(pages)} documents, {common['corpus']['pages']} pages, {chunk_count} chunks; {len(questions)} questions; "
          f"embedded in {embed_seconds}s")
    for name, report in reports.items():
        for mode, result in report["modes"].items():
            line = "  ".join(f"{k} {v:.3f}" for k, v in result["overall"].items() if k != "questions")
            print(f"{name}/{mode:<8}  {line}  no results {result['no_results']}")
            for style, sc in result["by_style"].items():
                print(f"   {style:<10} hit@1 {sc['hit@1']:.3f}  hit@5 {sc['hit@5']:.3f}  mrr@10 {sc['mrr@10']:.3f}  ({sc['questions']})")
    print(f"wrote {', '.join(f'results/{n}.json' for n in reports)}")


if __name__ == "__main__":
    main()
