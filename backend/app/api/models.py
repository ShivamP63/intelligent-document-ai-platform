from fastapi import APIRouter, Depends
from app.api.auth import current_user
from app.ml.classifier import LOW_CONFIDENCE_BELOW, model_card
from app.models import User

router = APIRouter(prefix="/models", tags=["models"])


@router.get("/document-type")
def document_type_model(_: User = Depends(current_user)):
    """The served classifier's model card: data, settings and held-out evaluation."""
    card = model_card()
    return {
        "version": card["version"],
        "task": card["task"],
        "trained_at": card["trained_at"],
        "labels": card["labels"],
        "low_confidence_below": LOW_CONFIDENCE_BELOW,
        "dataset": card["dataset"],
        "settings": {k: card["settings"][k] for k in ("model", "C", "features", "max_chars", "scikit_learn")},
        "metrics": {k: v for k, v in card["metrics"].items() if k != "validation"},
    }
