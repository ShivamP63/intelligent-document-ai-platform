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
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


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
