import os

# Settings are read when the app is imported, so test values must be in place first.
os.environ["JWT_SECRET"] = "test-only-secret-with-at-least-32-characters"
os.environ["APP_ENV"] = "test"

from itertools import count  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.documents import get_storage_dir  # noqa: E402
from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import login_throttle  # noqa: E402

PASSWORD = "correct-horse-battery"


@pytest.fixture
def client(tmp_path):
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage_dir] = lambda: tmp_path / "uploads"
    login_throttle.reset()
    with TestClient(app) as test_client:
        test_client.engine = engine  # for run_jobs
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


def run_jobs(client) -> int:
    """Run every due background job now, as the API's worker would; returns how many ran."""
    from app.jobs.queue import process_next
    ran = 0
    while process_next(client.engine):
        ran += 1
    return ran


_user_numbers = count(1)


@pytest.fixture
def register(client):
    """Registers a new user and returns (email, Authorization headers)."""
    def _register(email: str | None = None) -> tuple[str, dict[str, str]]:
        email = email or f"user{next(_user_numbers)}@example.com"
        response = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
        assert response.status_code == 201, response.text
        return email, {"Authorization": f"Bearer {response.json()['access_token']}"}
    return _register


@pytest.fixture
def auth(register) -> dict[str, str]:
    return register()[1]


# ---- PostgreSQL ----------------------------------------------------------------------------
# Features that rely on PostgreSQL (full-text search, later pgvector) are tested against a real
# PostgreSQL database migrated with Alembic, never SQLite. Set TEST_POSTGRES_URL to an empty
# database you can wipe; CI does this in the postgres job. Without it these tests are skipped
# and pytest reports them as skipped.
from pathlib import Path  # noqa: E402

from sqlalchemy import text  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def postgres_url():
    url = os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL is not set; PostgreSQL tests need a real database")
    from alembic import command
    from alembic.config import Config

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "migrations"))
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
    return url


@pytest.fixture
def pg_client(postgres_url, tmp_path):
    engine = create_engine(postgres_url)
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE users, documents, model_versions RESTART IDENTITY CASCADE"))

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage_dir] = lambda: tmp_path / "uploads"
    login_throttle.reset()
    with TestClient(app) as test_client:
        test_client.engine = engine  # for run_jobs
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def pg_register(pg_client):
    def _register(email: str | None = None) -> tuple[str, dict[str, str]]:
        email = email or f"user{next(_user_numbers)}@example.com"
        response = pg_client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
        assert response.status_code == 201, response.text
        return email, {"Authorization": f"Bearer {response.json()['access_token']}"}
    return _register
