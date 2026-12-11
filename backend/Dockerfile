# The embedding model is fetched in its own stage, pinned by revision and SHA-256, so it is
# downloaded once and cached until the pinned files change, not on every code change.
FROM python:3.12-slim AS model
WORKDIR /src
COPY app/__init__.py app/__init__.py
COPY app/embeddings/__init__.py app/embeddings/files.py app/embeddings/download.py app/embeddings/
RUN python -m app.embeddings.download /models/bge-small-en-v1.5

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 EMBEDDING_MODEL_DIR=/models/bge-small-en-v1.5
WORKDIR /app
COPY --from=model /models /models
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir .
COPY migrations ./migrations
COPY alembic.ini ./
RUN mkdir -p /storage/uploads
# Reported by /api/health so a deploy can confirm which commit is running.
ARG GIT_SHA=dev
ENV APP_VERSION=$GIT_SHA
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*"]
