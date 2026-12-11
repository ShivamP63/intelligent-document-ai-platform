from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.auth import router as auth_router
from app.api.documents import router as documents_router
from app.api.health import router as health_router
from app.api.models import router as models_router
from app.api.questions import router as questions_router
from app.config import Settings, get_settings
from app.jobs.worker import start_worker, stop_worker


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()  # fails fast when JWT_SECRET is missing or weak
    # The interactive API docs stay available locally but are not published in production.
    docs = not settings.is_production

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.run_worker:
            start_worker()
        try:
            yield
        finally:
            stop_worker()

    app = FastAPI(
        lifespan=lifespan,
        title="Intelligent Document API",
        version="0.1.0",
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    for router in (health_router, auth_router, documents_router, models_router, questions_router):
        app.include_router(router, prefix="/api")
    return app


app = create_app()
