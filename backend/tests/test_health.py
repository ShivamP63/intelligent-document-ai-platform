from fastapi.testclient import TestClient
import pytest
from app.config import load_settings
from app.main import create_app


def test_health_reports_database_and_version(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["version"]


def test_missing_or_weak_jwt_secret_stops_startup(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        load_settings()
    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        load_settings()


def test_api_docs_are_hidden_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    production = TestClient(create_app(load_settings()))
    assert production.get("/docs").status_code == 404
    assert production.get("/openapi.json").status_code == 404
    monkeypatch.setenv("APP_ENV", "development")
    assert TestClient(create_app(load_settings())).get("/docs").status_code == 200
