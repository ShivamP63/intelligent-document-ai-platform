"""What a document's background processing does, after its text has been extracted at upload.

Each step can be run again safely: chunks are replaced, and a new classification is added to the
document's history. Embeddings for semantic search will be the next step here.
"""
from sqlalchemy import delete
from sqlalchemy.orm import Session
from app.ml.classifier import NotEnoughText
from app.ml.records import classify_document, ensure_model_version
from app.models import Document, DocumentChunk
from app.processing.chunking import CHUNKER_VERSION, chunk_pages


def chunk(db: Session, document: Document) -> None:
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    texts = [page.extracted_text for page in document.pages]
    db.add_all(DocumentChunk(document_id=document.id, page_number=c.page_number, chunk_index=c.chunk_index,
                             char_start=c.char_start, char_end=c.char_end, text=c.text, chunker_version=CHUNKER_VERSION)
               for c in chunk_pages(texts))


def classify(db: Session, document: Document) -> None:
    ensure_model_version(db)
    try:
        classify_document(db, document, "\n".join(page.extracted_text for page in document.pages))
    except NotEnoughText:
        pass  # too short to classify is a normal outcome, not a failure


STEPS = {"index": (chunk, classify)}
