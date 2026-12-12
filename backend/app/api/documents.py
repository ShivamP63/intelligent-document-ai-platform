import logging
from pathlib import Path
from uuid import UUID, uuid4
from dataclasses import asdict
from typing import Literal
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.api.auth import current_user
from app.config import get_settings
from app.db import get_db
from app.jobs.queue import AlreadyQueued, enqueue
from app.jobs.worker import notify_worker
from app.models import Document, DocumentPage, User
from app.ml.classifier import NotEnoughText
from app.ml.records import classify_document, ensure_model_version
from app.processing.pdf import extract_pages
from app.schemas import ClassificationOut, DocumentOut, DocumentPageOut, ProcessingHistoryOut, ProcessingOut, SearchOut
from app.embeddings.provider import EmbeddingUnavailable
from app.search.hybrid import hybrid_search
from app.search.keyword import EmptyQuery, keyword_search
from app.search.semantic import semantic_search

router = APIRouter(prefix="/documents", tags=["documents"])
log = logging.getLogger(__name__)
MAX_FILE_BYTES = 10 * 1024 * 1024
LIBRARY_LIMIT = 50


def get_storage_dir() -> Path:
    return get_settings().upload_dir


def owned_document(document_id: UUID, db: Session, user: User) -> Document:
    """The user's document, or 404 — also for other users' documents, so ids reveal nothing."""
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == user.id))
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    storage_dir: Path = Depends(get_storage_dir),
    user: User = Depends(current_user),
):
    filename = Path((file.filename or "").replace("\\", "/")).name
    if not filename or len(filename) > 255 or not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Only .pdf files are supported")
    if file.content_type not in {"application/pdf", "application/octet-stream"}:
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Expected PDF content type")
    data = file.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="PDF exceeds 10 MB limit")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid PDF signature")
    # Extraction stays in the request (milliseconds), so a scanned or broken PDF is rejected at once
    # with a clear message. Search indexing and classification run in a background job.
    pages = extract_pages(data)

    stored_filename = f"{uuid4().hex}.pdf"
    storage_dir.mkdir(parents=True, exist_ok=True)
    stored_path = storage_dir / stored_filename
    stored_path.write_bytes(data)
    try:
        document = Document(
            original_filename=filename,
            stored_filename=stored_filename,
            owner_id=user.id,
            content_type="application/pdf",
            size_bytes=len(data),
            page_count=len(pages),
            status="PROCESSED",
        )
        document.pages = [DocumentPage(page_number=n, extracted_text=text) for n, text in enumerate(pages, start=1)]
        db.add(document)
        enqueue(db, document)
        db.commit()
        db.refresh(document)
        notify_worker()
        return document
    except SQLAlchemyError:
        db.rollback()
        stored_path.unlink(missing_ok=True)
        log.exception("Saving an uploaded document failed")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to save document")


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = select(Document).where(Document.owner_id == user.id).order_by(Document.created_at.desc()).limit(LIBRARY_LIMIT)
    return db.scalars(query).all()


@router.get("/search", response_model=SearchOut)
def search_documents(
    q: str = Query(min_length=1, max_length=200, description="Words or phrases; supports \"quoted phrases\", OR and -exclude"),
    limit: int = Query(10, ge=1, le=50),
    document_id: UUID | None = Query(None, description="Only search this document"),
    mode: Literal["keyword", "semantic", "hybrid"] = Query("keyword", description="keyword: words (PostgreSQL full-text search); semantic: meaning (embeddings); hybrid: both, merged by rank"),
    match: Literal["all", "any"] = Query("all", description="Keyword mode only. all: every word must appear; any: at least one, ranked by how well they match"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Search the signed-in user's documents; one result per matching page."""
    try:
        if mode == "keyword":
            hits = keyword_search(db, user.id, q, limit=limit, document_id=document_id, match=match)
        elif mode == "semantic":
            hits = semantic_search(db, user.id, q, limit=limit, document_id=document_id)
        else:
            hits = hybrid_search(db, user.id, q, limit=limit, document_id=document_id)
    except EmptyQuery as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    except EmbeddingUnavailable as error:
        log.exception("Embedding model unavailable")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Search by meaning is unavailable right now; keyword search still works.") from error
    return {"query": q, "mode": mode, "match": match if mode == "keyword" else None, "results": [asdict(hit) for hit in hits]}


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return owned_document(document_id, db, user)


@router.get("/{document_id}/pages", response_model=list[DocumentPageOut])
def get_pages(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return owned_document(document_id, db, user).pages


@router.post("/{document_id}/classify", response_model=ClassificationOut)
def classify(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Classify (or re-classify) a document with the current model; earlier results are kept."""
    doc = owned_document(document_id, db, user)
    ensure_model_version(db)
    try:
        result = classify_document(db, doc, "\n".join(page.extracted_text for page in doc.pages))
    except NotEnoughText as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    db.commit()
    db.refresh(result)
    return result


@router.get("/{document_id}/processing", response_model=ProcessingHistoryOut)
def processing(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The document's latest processing job with its progress, and up to 10 earlier runs."""
    jobs = owned_document(document_id, db, user).jobs  # newest first
    out = [ProcessingOut.model_validate(job) for job in jobs[:11]]
    return ProcessingHistoryOut(current=out[0] if out else None, history=out[1:])


@router.post("/{document_id}/process", response_model=ProcessingOut, status_code=status.HTTP_202_ACCEPTED)
def process(document_id: UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Queue the document's processing again (after a failure, or to use newer models); 409 if one is in progress."""
    doc = owned_document(document_id, db, user)
    try:
        job = enqueue(db, doc)
    except AlreadyQueued as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This document is already being processed") from error
    db.commit()
    db.refresh(job)
    notify_worker()
    return job


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: UUID,
    db: Session = Depends(get_db),
    storage_dir: Path = Depends(get_storage_dir),
    user: User = Depends(current_user),
):
    doc = owned_document(document_id, db, user)
    stored_path = storage_dir / doc.stored_filename
    db.delete(doc)  # pages go with it (ORM cascade and ON DELETE CASCADE)
    db.commit()
    stored_path.unlink(missing_ok=True)  # after the commit, so a failed delete keeps the file
    return Response(status_code=status.HTTP_204_NO_CONTENT)
