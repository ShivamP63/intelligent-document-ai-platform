FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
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
