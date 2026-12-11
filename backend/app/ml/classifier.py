"""Document-type classifier: TF-IDF features and logistic regression, trained by training/train.py.

The model is stored as plain JSON (vocabulary, IDF weights, coefficients) rather than a pickle,
so loading it cannot run code, and it is checked against the SHA-256 in its model card.
"""
import gzip
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from app.ml.preprocess import clean_text

ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
MODEL_VERSION = "document-type-v1"
LABEL_NAMES = {
    "rule": "Rule",
    "proposed_rule": "Proposed rule",
    "notice": "Notice",
    "presidential_document": "Presidential document",
}
LOW_CONFIDENCE_BELOW = 0.6
MIN_CHARS = 200
VECTORIZER_SETTINGS = {
    "lowercase": True,
    "token_pattern": r"(?u)\b[a-zA-Z][a-zA-Z]+\b",  # words only: dates and docket numbers say little about type
    "ngram_range": (1, 2),
    "min_df": 2,
    "max_df": 0.9,
    "sublinear_tf": True,
    "max_features": 50_000,
    "dtype": np.float64,
}


class NotEnoughText(ValueError):
    pass


@dataclass(frozen=True)
class Prediction:
    label: str
    confidence: float
    scores: dict[str, float]
    model_version: str
    similarity: float
    recognised: bool  # vocabulary close enough to the training documents for the label to apply

    @property
    def low_confidence(self) -> bool:
        return self.confidence < LOW_CONFIDENCE_BELOW


@dataclass(frozen=True)
class LoadedModel:
    pipeline: Pipeline
    centroids: np.ndarray  # one unit-length TF-IDF centroid per class, in pipeline class order
    similarity_threshold: float

    def similarity(self, texts: list[str]) -> np.ndarray:
        """Cosine similarity of each text to the nearest class centroid."""
        vectors = self.pipeline.named_steps["tfidf"].transform(texts)
        return np.asarray((vectors @ self.centroids.T).max(axis=1)).ravel()


def load_model(path: Path) -> LoadedModel:
    data = json.loads(gzip.decompress(path.read_bytes()))
    return LoadedModel(_build_pipeline(data), np.asarray(data["centroids"], dtype=np.float64), float(data["similarity_threshold"]))


def load_pipeline(path: Path) -> Pipeline:
    return _build_pipeline(json.loads(gzip.decompress(path.read_bytes())))


def _build_pipeline(data: dict) -> Pipeline:
    vectorizer = TfidfVectorizer(**VECTORIZER_SETTINGS)
    vectorizer.vocabulary_ = {term: index for index, term in enumerate(data["vocabulary"])}
    vectorizer.idf_ = np.asarray(data["idf"], dtype=np.float64)
    model = LogisticRegression()
    model.classes_ = np.asarray(data["classes"])
    model.coef_ = np.asarray(data["coef"], dtype=np.float64)
    model.intercept_ = np.asarray(data["intercept"], dtype=np.float64)
    return Pipeline([("tfidf", vectorizer), ("model", model)])


@lru_cache
def model_card() -> dict:
    return json.loads((ARTIFACTS / f"{MODEL_VERSION}.card.json").read_text(encoding="utf-8"))


@lru_cache
def _model() -> LoadedModel:
    path = ARTIFACTS / model_card()["artifact"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != model_card()["artifact_sha256"]:
        raise RuntimeError(f"{path.name} does not match the SHA-256 in its model card")
    return load_model(path)


def classify(text: str) -> Prediction:
    cleaned = clean_text(text)
    if len(cleaned) < MIN_CHARS:
        raise NotEnoughText("The document has too little text to classify")
    model = _model()
    probabilities = model.pipeline.predict_proba([cleaned])[0]
    classes = model.pipeline.named_steps["model"].classes_
    best = int(probabilities.argmax())
    similarity = float(model.similarity([cleaned])[0])
    return Prediction(
        label=str(classes[best]),
        confidence=round(float(probabilities[best]), 4),
        scores={str(c): round(float(p), 4) for c, p in zip(classes, probabilities)},
        model_version=MODEL_VERSION,
        similarity=round(similarity, 4),
        recognised=similarity >= model.similarity_threshold,
    )
