import logging
from functools import lru_cache
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.answers import service
from app.answers.groq import GroqAnswerModel
from app.answers.provider import AnswerModel
from app.api.auth import current_user
from app.api.documents import owned_document
from app.config import get_settings
from app.db import get_db
from app.embeddings.provider import EmbeddingUnavailable
from app.models import User
from app.schemas import AnswerOut, QuestionIn

router = APIRouter(prefix="/questions", tags=["questions"])
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_answer_model() -> AnswerModel | None:
    """Groq's free plan when GROQ_API_KEY is set; otherwise None, and answers quote the documents."""
    settings = get_settings()
    return GroqAnswerModel(settings.groq_api_key, settings.answer_model) if settings.groq_api_key else None


def get_daily_limit() -> int:
    return get_settings().questions_per_day


@router.post("", response_model=AnswerOut)
def ask(
    body: QuestionIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    model: AnswerModel | None = Depends(get_answer_model),
    daily_limit: int = Depends(get_daily_limit),
):
    """Answer a question from the signed-in user's documents, citing the pages used.

    status is answered (written by the model from the passages), quoted (the closest sentences, when
    the model is unavailable) or not_found (the documents do not contain the answer).
    """
    question = " ".join(body.question.split())
    if len(question) < 3:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Ask a question of at least 3 characters")
    if body.document_id is not None:
        owned_document(body.document_id, db, user)  # 404 for another user's document
    try:
        result = service.answer(db, user.id, question, model, body.document_id, daily_limit)
    except service.DailyLimitReached as error:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You have asked {daily_limit} questions today, the daily limit. Try again tomorrow (UTC).") from error
    except EmbeddingUnavailable as error:
        log.exception("Embedding model unavailable")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Answering is unavailable right now; keyword search still works.") from error
    return {
        "question": result.question,
        "status": result.status,
        "answer": result.text,
        "citations": [{"number": p.number, "chunk_id": p.chunk_id, "document_id": p.document_id, "filename": p.filename,
                       "page_number": p.page_number, "text": p.text} for p in result.citations],
        "provider": result.provider,
        "model": result.model,
        "fallback_reason": result.fallback_reason,
        "prompt_version": result.prompt_version,
        "questions_left_today": max(0, daily_limit - service.questions_today(db, user.id)),
    }
