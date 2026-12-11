"""Runtime configuration, read from environment variables.

The API refuses to start without a strong JWT secret: a missing or short secret would
let anyone forge login tokens, so there is deliberately no built-in fallback.
"""
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

LOCAL_DATABASE_URL = "postgresql+psycopg://docai_dev:change_me_local_only@localhost:5434/docai_local"
MIN_JWT_SECRET_LENGTH = 32
DEFAULT_ORIGINS = "http://localhost:5174,http://127.0.0.1:5174,https://intelligent-document-ai-demo.vercel.app"
# backend/app/config.py -> repository root locally, or / inside the container (/app/app/config.py).
DEFAULT_UPLOAD_DIR = Path(__file__).resolve().parents[2] / "storage" / "uploads"


def database_url() -> str:
    """Kept separate from Settings so migrations can run without the API's secrets."""
    return os.getenv("DATABASE_URL", LOCAL_DATABASE_URL)


@dataclass(frozen=True)
class Settings:
    environment: str
    jwt_secret: str
    allowed_origins: tuple[str, ...]
    upload_dir: Path
    version: str
    run_worker: bool
    # Answers (M4): Groq's free plan. Without a key, answers quote the documents instead.
    groq_api_key: str | None = None
    answer_model: str = "openai/gpt-oss-120b"
    questions_per_day: int = 20

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


def load_settings() -> Settings:
    secret = os.getenv("JWT_SECRET", "")
    if len(secret) < MIN_JWT_SECRET_LENGTH:
        raise RuntimeError(
            f"JWT_SECRET must be set to a random value of at least {MIN_JWT_SECRET_LENGTH} characters"
        )
    origins = os.getenv("ALLOWED_ORIGINS", DEFAULT_ORIGINS)
    return Settings(
        environment=os.getenv("APP_ENV", "development"),
        jwt_secret=secret,
        allowed_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        upload_dir=Path(os.getenv("UPLOAD_DIR", str(DEFAULT_UPLOAD_DIR))),
        version=os.getenv("APP_VERSION", "dev"),
        # The background job worker runs in the API process; tests run jobs explicitly instead.
        run_worker=os.getenv("RUN_WORKER", "false" if os.getenv("APP_ENV") == "test" else "true").lower() == "true",
        groq_api_key=os.getenv("GROQ_API_KEY") or None,
        answer_model=os.getenv("ANSWER_MODEL", "openai/gpt-oss-120b"),
        questions_per_day=int(os.getenv("QUESTIONS_PER_DAY", "20")),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
