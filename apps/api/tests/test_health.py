import asyncio

from fastapi.testclient import TestClient

from app.core import readiness
from app.main import app

client = TestClient(app)


def test_api_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_ready_checks_dependencies(monkeypatch) -> None:
    async def ready() -> dict[str, object]:
        return {
            "status": "ready",
            "service": "api",
            "dependencies": {"database": True, "redis": True},
        }

    monkeypatch.setattr("app.main.readiness_payload", ready)
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_api_ready_reports_unavailable_dependencies(monkeypatch) -> None:
    async def unavailable() -> dict[str, object]:
        return {
            "status": "unavailable",
            "service": "api",
            "dependencies": {"database": False, "redis": True},
        }

    monkeypatch.setattr("app.main.readiness_payload", unavailable)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["dependencies"]["database"] is False


def test_request_id_is_returned_and_metrics_expose_bounded_labels() -> None:
    response = client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "trace-123"

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "http_requests_total" in metrics.text
    assert 'route="/health"' in metrics.text
    assert "request_id" not in metrics.text


def test_readiness_payload_reports_dependency_state(monkeypatch) -> None:
    async def database_ready() -> bool:
        return True

    async def redis_unavailable() -> bool:
        return False

    monkeypatch.setattr(readiness, "_check_database", database_ready)
    monkeypatch.setattr(readiness, "_check_redis", redis_unavailable)
    status = asyncio.run(readiness.check_dependencies())
    assert status.ready is False
    assert status.database is True
    assert status.redis is False
