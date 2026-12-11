"""Saving predictions: links each result to the model version that produced it."""
from datetime import datetime
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.ml.classifier import MODEL_VERSION, classify, model_card
from app.models import ClassificationResult, Document, ModelVersion


def ensure_model_version(db: Session) -> None:
    """Record the served model once, in its own transaction, so a race cannot fail an upload."""
    if db.get(ModelVersion, MODEL_VERSION) is not None:
        return
    card = model_card()
    db.add(ModelVersion(
        version=card["version"], task=card["task"], artifact_sha256=card["artifact_sha256"],
        settings=card["settings"], metrics=card["metrics"], trained_at=datetime.fromisoformat(card["trained_at"]),
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def classify_document(db: Session, document: Document, text: str) -> ClassificationResult:
    """Classify the text and attach the result to the document (the caller commits)."""
    prediction = classify(text)
    result = ClassificationResult(
        model_version=prediction.model_version, label=prediction.label,
        confidence=prediction.confidence, scores=prediction.scores,
        similarity=prediction.similarity, recognised=prediction.recognised,
    )
    document.classifications.insert(0, result)
    return result
