"""Answering a question from the user's own documents, with page citations.

1. Retrieve: semantic search over the user's chunks (the best method on the evaluation set), keeping
   the best passage from each of the top PASSAGES pages.
2. Not enough context: with no passages, or when even the closest passage is far from the question
   (below MIN_SCORE), say the documents do not contain the answer without calling any model.
3. Generate: the configured model answers from the numbered passages only, citing them, or says
   NOT_FOUND. Citations to passages that were not sent are removed; an answer left with no valid
   citation is not shown, because nothing would ground it.
4. Fall back: when no model is configured, the model's free quota is used up, it fails, or its answer
   is uncited, quote the closest sentences instead (app/answers/extractive.py). There is never an
   automatic switch to another (paid) model.
"""
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.answers.extractive import quote_answer
from app.answers.prompt import PROMPT_VERSION, SYSTEM, Passage, cited_numbers, is_not_found, normalise, remove_invalid_citations, user_message
from app.answers.provider import AnswerModel, GenerationFailed, RateLimited
from app.embeddings.bge import get_embedder
from app.models import DocumentChunk, QuestionUsage
from app.search.semantic import semantic_search

PASSAGES = 5
# Cosine similarity (BGE-small) of the closest passage below which the documents are taken not to hold
# the answer, so no model is called. On backend/evaluation/answers the closest passage scored 0.649 or more
# for all 40 answerable questions but 0.522 to 0.750 for the 14 unanswerable ones: no cut-off separates
# them. Short, general questions also score lower ("When are comments due?" scored 0.608 against a page
# that answers it), so the cut-off is kept low: it only skips clearly unrelated questions, and the model's
# NOT_FOUND handles the rest. Recalibrate if the embedding model changes.
MIN_SCORE = 0.55
DEFAULT_COOLDOWN_SECONDS = 60

ANSWERED, QUOTED, NOT_FOUND = "answered", "quoted", "not_found"
log = logging.getLogger(__name__)


class DailyLimitReached(Exception):
    pass


@dataclass
class Answer:
    question: str
    status: str  # answered (written by the model), quoted (sentences from the documents) or not_found
    text: str | None
    citations: list[Passage]
    provider: str | None
    model: str | None
    fallback_reason: str | None  # why a quoted answer was given instead of a written one
    passages: list[Passage] = field(default_factory=list)  # everything retrieved, for evaluation
    top_score: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int = 0
    prompt_version: str = PROMPT_VERSION


class _Cooldown:
    """After a 429, stop calling the provider until its limit has reset (shared by all users)."""

    def __init__(self):
        self._until = 0.0
        self._lock = threading.Lock()

    def active(self) -> bool:
        return time.monotonic() < self._until

    def start(self, seconds: float | None) -> None:
        with self._lock:
            self._until = max(self._until, time.monotonic() + (seconds or DEFAULT_COOLDOWN_SECONDS))

    def reset(self) -> None:
        self._until = 0.0


cooldown = _Cooldown()


def questions_today(db: Session, user_id: UUID) -> int:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(select(func.count()).select_from(QuestionUsage)
                     .where(QuestionUsage.user_id == user_id, QuestionUsage.created_at >= start)) or 0


def retrieve(db: Session, user_id: UUID, question: str, document_id: UUID | None = None) -> list[Passage]:
    hits = semantic_search(db, user_id, question, limit=PASSAGES, document_id=document_id)
    texts = dict(db.execute(select(DocumentChunk.id, DocumentChunk.text)
                            .where(DocumentChunk.id.in_([h.chunk_id for h in hits]))).all())
    return [Passage(n, h.chunk_id, h.document_id, h.filename, h.page_number, " ".join(texts[h.chunk_id].split()), h.score)
            for n, h in enumerate(hits, start=1)]


def answer(db: Session, user_id: UUID, question: str, model: AnswerModel | None, document_id: UUID | None = None,
           daily_limit: int | None = None) -> Answer:
    """Answer and record the usage (without the question's text). Raises DailyLimitReached."""
    if daily_limit is not None and questions_today(db, user_id) >= daily_limit:
        raise DailyLimitReached()
    started = time.perf_counter()
    result = _answer(db, user_id, question, model, document_id)
    result.latency_ms = round((time.perf_counter() - started) * 1000)
    db.add(QuestionUsage(user_id=user_id, outcome=result.status, provider=result.provider, model=result.model,
                         prompt_version=result.prompt_version, fallback_reason=result.fallback_reason,
                         prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
                         top_score=result.top_score, latency_ms=result.latency_ms))
    db.commit()
    return result


def _answer(db: Session, user_id: UUID, question: str, model: AnswerModel | None, document_id: UUID | None) -> Answer:
    passages = retrieve(db, user_id, question, document_id)
    top = passages[0].score if passages else None
    if not passages or top < MIN_SCORE:
        return Answer(question, NOT_FOUND, None, [], None, None, None, passages, top)

    reason = None
    if model is None:
        reason = "not_configured"
    elif cooldown.active():
        reason = "rate_limited"
    else:
        try:
            generation = model.generate(SYSTEM, user_message(question, passages))
        except RateLimited as error:
            cooldown.start(error.retry_after)
            reason = "rate_limited"
        except GenerationFailed:
            log.exception("Answer model failed")
            reason = "model_error"
        else:
            base = dict(passages=passages, top_score=top, prompt_tokens=generation.prompt_tokens,
                        completion_tokens=generation.completion_tokens)
            generated = normalise(generation.text)
            if is_not_found(generated):
                return Answer(question, NOT_FOUND, None, [], model.provider, generation.model, None, **base)
            numbers = cited_numbers(generated, passages)
            if numbers:
                text = remove_invalid_citations(generated, passages)
                return Answer(question, ANSWERED, text, [passages[n - 1] for n in numbers], model.provider,
                              generation.model, None, **base)
            reason = "uncited"  # an answer that cites nothing it was given is not shown
            fallback = _quoted(question, passages, reason)
            # The model was called (and used tokens), so it is recorded even though its text is not shown.
            fallback.provider, fallback.model = model.provider, generation.model
            fallback.prompt_tokens, fallback.completion_tokens = generation.prompt_tokens, generation.completion_tokens
            return fallback
    return _quoted(question, passages, reason)


def _quoted(question: str, passages: list[Passage], reason: str) -> Answer:
    text, numbers = quote_answer(question, passages, get_embedder())
    return Answer(question, QUOTED, text, [passages[n - 1] for n in numbers], None, None, reason, passages,
                  passages[0].score)
