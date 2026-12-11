"""Score cited answers on real Federal Register PDFs with questions whose answers are known.

    GROQ_API_KEY=... python -m evaluation.answers.evaluate --database-url postgresql+psycopg://.../docai_eval
    python -m evaluation.answers.evaluate --database-url ... --model none     # quoted answers only

Uses the retrieval evaluation's corpus and its 40 questions (same documents, pages and checks), plus:
  - expected.jsonl: for each of those questions, the facts a correct answer must state. Each entry is a
    list of groups; every group must match, and a group matches if any of its phrases appears (case
    ignored, whole words). This is a lenient automatic check, not a judgement of wording.
  - unanswerable.jsonl: questions the corpus does not answer. Each lists phrases that would hold the
    answer; the script refuses to run if any of them appears anywhere in the corpus.

Every question goes through the app's own answer service (retrieval, prompt, citation checks,
fallbacks). Groq's free plan allows about 8,000 tokens a minute, so the run is paced and waits when
Groq answers 429; it does not count a rate-limited question as a quoted answer.
Writes results/<name>.json with per-question details and the summary.
"""
import argparse
import json
import logging
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from evaluation.retrieval import evaluate as retrieval

HERE = Path(__file__).resolve().parent
TOKENS_PER_MINUTE = 7000  # stay under the free plan's 8,000
MAX_WAITS = 15


def load_jsonl(name: str) -> list[dict]:
    with open(HERE / name, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def matches(phrase: str, text: str) -> bool:
    pattern = re.escape(phrase)
    if phrase[:1].isalnum():
        pattern = r"\b" + pattern
    if phrase[-1:].isalnum():
        pattern += r"\b"
    return re.search(pattern, " ".join(text.split()), re.IGNORECASE) is not None


def states(terms: list[list[str]], text: str) -> bool:
    return all(any(matches(p, text) for p in group) for group in terms)


def without_markers(text: str | None) -> str:
    return re.sub(r"\[\d+\]", "", text or "")


def check_unanswerable(questions: list[dict], pages: dict[str, list[str]]) -> None:
    corpus = " ".join(" ".join(" ".join(p) for p in pages.values()).split())
    for q in questions:
        found = [a for a in q["absent"] if matches(a, corpus)]
        if found:
            sys.exit(f"{q['id']}: {found} appears in the corpus, so the question may be answerable")


class Pacer:
    """Keeps the tokens sent in any minute under the free plan's limit."""

    def __init__(self, per_minute: int):
        self.per_minute, self.used = per_minute, []

    def wait(self, next_tokens: int) -> None:
        while True:
            now = time.monotonic()
            self.used = [(t, n) for t, n in self.used if now - t < 60]
            if sum(n for _, n in self.used) + next_tokens <= self.per_minute or not self.used:
                return
            time.sleep(max(1.0, 60 - (now - self.used[0][0])))

    def add(self, tokens: int) -> None:
        self.used.append((time.monotonic(), tokens))


def run(db, user_id, question: str, model, pacer: Pacer):
    from app.answers import service

    estimate = 2500
    for _ in range(MAX_WAITS):
        if model is not None:
            pacer.wait(estimate)
        started = time.perf_counter()
        result = service._answer(db, user_id, question, model, None)
        result.latency_ms = round((time.perf_counter() - started) * 1000)
        db.rollback()
        if result.fallback_reason != "rate_limited":
            pacer.add((result.prompt_tokens or 0) + (result.completion_tokens or 0))
            return result
        service.cooldown.reset()
        print("  rate limited; waiting 60 s", flush=True)
        time.sleep(60)
    sys.exit("still rate limited after waiting; the daily token limit may be used up, try again tomorrow")


def summarise(rows: list[dict]) -> dict:
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    share = lambda rs, key: round(sum(1 for r in rs if r[key]) / len(rs), 4) if rs else None
    outcomes = lambda rs: {s: sum(1 for r in rs if r["status"] == s) for s in ("answered", "quoted", "not_found")}
    tokens = [r["prompt_tokens"] + r["completion_tokens"] for r in rows if r["prompt_tokens"] is not None]
    latencies = sorted(r["latency_ms"] for r in rows)
    return {
        "answerable": {
            "questions": len(answerable),
            "outcomes": outcomes(answerable),
            "retrieval_success": share(answerable, "retrieved"),
            "answer_correct": share(answerable, "correct"),
            "citation_correct": share(answerable, "cites_answer_page"),
            "correct_and_grounded": share(answerable, "grounded"),
            "wrongly_declined": share(answerable, "declined"),
        },
        "unanswerable": {
            "questions": len(unanswerable),
            "outcomes": outcomes(unanswerable),
            "correctly_declined": share(unanswerable, "declined"),
        },
        "latency_ms": {"median": statistics.median(latencies), "p90": latencies[int(0.9 * (len(latencies) - 1))]},
        "tokens_per_model_call": {"calls": len(tokens), "mean": round(statistics.mean(tokens)) if tokens else None,
                                  "max": max(tokens) if tokens else None},
        "top_score": {
            "answerable_min": min(r["top_score"] for r in answerable),
            "unanswerable_max": max(r["top_score"] for r in unanswerable),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("EVAL_DATABASE_URL"))
    parser.add_argument("--model", choices=["groq", "none"], default="groq" if os.getenv("GROQ_API_KEY") else "none",
                        help="groq (needs GROQ_API_KEY) or none (quoted answers only)")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("give --database-url or set EVAL_DATABASE_URL")

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    from app.processing.pdf import extract_pages

    corpus, questions = retrieval.load_corpus(), retrieval.load_questions()
    expected = {e["id"]: e["answer_terms"] for e in load_jsonl("expected.jsonl")}
    if set(expected) != {q["id"] for q in questions}:
        sys.exit("expected.jsonl must have exactly one entry per question in questions.jsonl")
    unanswerable = load_jsonl("unanswerable.jsonl")
    pdfs = retrieval.fetch_pdfs(corpus)
    pages = {number: extract_pages(data) for number, data in pdfs.items()}
    retrieval.check_questions(questions, pages)
    check_unanswerable(unanswerable, pages)
    for q in questions:  # the expected facts must be on the labelled page, or the check is meaningless
        if not states(expected[q["id"]], pages[q["document"]][q["page"] - 1]):
            sys.exit(f"{q['id']}: its expected answer terms are not on page {q['page']}")
    engine, user_id, ids, chunk_count, _ = retrieval.load_database(args.database_url, pages, {n: len(d) for n, d in pdfs.items()})

    from sqlalchemy.orm import Session
    from app.answers.groq import GroqAnswerModel
    from app.answers.prompt import PROMPT_VERSION
    from app.answers.service import MIN_SCORE, PASSAGES

    model = None
    if args.model == "groq":
        if not os.getenv("GROQ_API_KEY"):
            parser.error("--model groq needs GROQ_API_KEY")
        model = GroqAnswerModel(os.environ["GROQ_API_KEY"], os.getenv("ANSWER_MODEL", "openai/gpt-oss-120b"))
    pacer = Pacer(TOKENS_PER_MINUTE)

    rows = []
    items = [(q, True) for q in questions] + [(q, False) for q in unanswerable]
    with Session(engine) as db:
        for n, (q, answerable) in enumerate(items, start=1):
            result = run(db, user_id, q["question"], model, pacer)
            sent = [(ids[p.document_id], p.page_number) for p in result.passages]
            cited = [(ids[p.document_id], p.page_number) for p in result.citations]
            answer = without_markers(result.text)
            row = {"id": q["id"], "answerable": answerable, "question": q["question"], "status": result.status,
                   "fallback_reason": result.fallback_reason, "answer": result.text,
                   "cited": [f"{d} p{p}" for d, p in cited], "top_score": round(result.top_score, 4),
                   "latency_ms": result.latency_ms, "prompt_tokens": result.prompt_tokens,
                   "completion_tokens": result.completion_tokens, "declined": result.status == "not_found"}
            if answerable:
                correct_pages = {(q["document"], p) for p in q["correct_pages"]}
                cited_text = " ".join(p.text for p in result.citations)
                row["retrieved"] = any(s in correct_pages for s in sent)
                row["correct"] = result.status != "not_found" and states(expected[q["id"]], answer)
                row["cites_answer_page"] = any(c in correct_pages for c in cited)
                # Correct, and every expected fact is also in the passages it cites.
                row["grounded"] = row["correct"] and states(expected[q["id"]], cited_text)
            rows.append(row)
            print(f"{n:>2}/{len(items)} {q['id']} {result.status:<9} "
                  + (f"correct={row['correct']} cites_page={row['cites_answer_page']}" if answerable else f"declined={row['declined']}"),
                  flush=True)
    engine.dispose()

    name = f"groq-{model.model.split('/')[-1]}" if model else "quoted"
    report = {
        "method": "semantic retrieval + " + (f"{model.provider} {model.model}" if model else "quoted sentences (no language model)"),
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prompt_version": PROMPT_VERSION,
        "settings": {"passages": PASSAGES, "min_score": MIN_SCORE},
        "corpus": {"documents": len(pages), "chunks": chunk_count},
        "question_sets": {"answerable": len(questions), "unanswerable": len(unanswerable)},
        "summary": summarise(rows),
        "questions": rows,
    }
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    print(f"wrote results/{name}.json")


if __name__ == "__main__":
    main()
