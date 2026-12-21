"""Initial backend connectivity and health endpoint tests."""

from fastapi.testclient import TestClient

from app.db.session import check_db_connection
from app.main import app


def test_postgres_connectivity() -> None:
    """Verify PostgreSQL responds to SELECT 1."""
    ok, error = check_db_connection()
    assert ok is True, f"PostgreSQL connection failed: {error}"


def test_health_endpoint() -> None:
    """Verify /health returns 200 OK and connected database status."""
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}
