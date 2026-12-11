"""What a document's background processing does, after its text has been extracted at upload.

Each step can be run again safely: chunks are replaced (their embeddings go with them), and a new
classification is added to the document's history.
"""
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.ml.classifier import NotEnoughText
from app.ml.records import classify_document, ensure_model_version
from app.embeddings.bge import get_embedder
from app.models import ChunkEmbedding, Document, DocumentChunk
from app.processing.chunking import CHUNKER_VERSION, chunk_pages


def chunk(db: Session, document: Document) -> None:
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    texts = [page.extracted_text for page in document.pages]
    db.add_all(DocumentChunk(document_id=document.id, page_number=c.page_number, chunk_index=c.chunk_index,
                             char_start=c.char_start, char_end=c.char_end, text=c.text, chunker_version=CHUNKER_VERSION)
               for c in chunk_pages(texts))
    db.flush()  # gives the new chunks their ids for the embedding step


def classify(db: Session, document: Document) -> None:
    ensure_model_version(db)
    try:
        classify_document(db, document, "\n".join(page.extracted_text for page in document.pages))
    except NotEnoughText:
        pass  # too short to classify is a normal outcome, not a failure


def embed(db: Session, document: Document) -> None:
    """Embed the document's chunks with the local model (about 0.2 s per chunk on one CPU thread)."""
    embedder = get_embedder()
    chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)
                        .order_by(DocumentChunk.chunk_index)).all()
    if not chunks:
        return
    vectors = embedder.embed_documents([c.text for c in chunks])
    db.add_all(ChunkEmbedding(chunk_id=c.id, model=embedder.name, embedding=v) for c, v in zip(chunks, vectors))


STEPS = {"index": (chunk, classify, embed)}
