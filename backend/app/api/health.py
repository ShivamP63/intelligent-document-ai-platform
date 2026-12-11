from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.config import get_settings
from app.db import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Reports the deployed version and whether the database answers; used by deploys."""
    body = {"status": "ok", "project": "document-ai", "version": get_settings().version, "database": "ok"}
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        body.update(status="degraded", database="unavailable")
        return JSONResponse(body, status_code=503)
    return body
