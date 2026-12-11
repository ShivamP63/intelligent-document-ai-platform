from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, computed_field
from app.ml.classifier import LABEL_NAMES, LOW_CONFIDENCE_BELOW


class ClassificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())
    label: str
    confidence: float
    scores: dict[str, float]
    model_version: str
    recognised: bool
    created_at: datetime

    @computed_field
    @property
    def label_name(self) -> str:
        return LABEL_NAMES.get(self.label, self.label)

    @computed_field
    @property
    def low_confidence(self) -> bool:
        return self.confidence < LOW_CONFIDENCE_BELOW


class ProcessingOut(BaseModel):
    """A document's latest background processing job. Internal error details are not included."""
    model_config = ConfigDict(from_attributes=True)
    status: str  # queued, running, succeeded or failed
    attempts: int
    max_attempts: int
    created_at: datetime
    finished_at: datetime | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    original_filename: str
    content_type: str
    size_bytes: int
    page_count: int
    status: str
    created_at: datetime
    classification: ClassificationOut | None = None
    processing: ProcessingOut | None = None


class ExcerptSegment(BaseModel):
    text: str
    match: bool


class SearchHitOut(BaseModel):
    chunk_id: int
    document_id: UUID
    filename: str
    page_number: int
    score: float
    excerpt: list[ExcerptSegment]


class SearchOut(BaseModel):
    query: str
    mode: str
    match: str | None = None
    results: list[SearchHitOut]


class DocumentPageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    page_number: int
    extracted_text: str
