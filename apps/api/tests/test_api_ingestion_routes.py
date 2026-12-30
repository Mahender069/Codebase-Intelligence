from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.v1 import router as route_module
from app.main import app

client = TestClient(app)


def test_ingestion_enqueues_only_supported_public_github_sources(monkeypatch) -> None:
    async def fake_enqueue(
        repo_url: str,
        *,
        include_history: bool,
    ) -> dict[str, object]:
        assert repo_url == "https://github.com/example/project"
        assert include_history is False
        return {"job_id": "job-1", "status": "queued", "queued": 1}

    monkeypatch.setattr(route_module, "enqueue_public_repository", fake_enqueue)
    monkeypatch.setattr(route_module.settings, "environment", "development")
    response = client.post(
        "/api/v1/ingest",
        json={"repo_url": "https://github.com/example/project"},
    )

    assert response.status_code == 202
    assert response.json() == {"job_id": "job-1", "status": "queued", "queued": 1}


def test_ingestion_can_opt_in_to_public_history(monkeypatch) -> None:
    async def fake_enqueue(
        repo_url: str,
        *,
        include_history: bool,
    ) -> dict[str, object]:
        assert repo_url == "https://github.com/example/project"
        assert include_history is True
        return {"job_id": "job-2", "status": "queued", "queued": 1}

    monkeypatch.setattr(route_module, "enqueue_public_repository", fake_enqueue)
    monkeypatch.setattr(route_module.settings, "environment", "development")
    response = client.post(
        "/api/v1/ingest",
        json={
            "repo_url": "https://github.com/example/project",
            "include_history": True,
        },
    )

    assert response.status_code == 202
    assert response.json()["job_id"] == "job-2"


def test_ingestion_rejects_private_token_fields(monkeypatch) -> None:
    monkeypatch.setattr(route_module.settings, "environment", "development")
    response = client.post(
        "/api/v1/ingest",
        json={
            "repo_url": "https://github.com/example/project",
            "github_token": "must-not-be-accepted",
        },
    )

    assert response.status_code == 422


def test_ingestion_rejects_non_github_targets_without_network_or_database() -> None:
    response = client.post("/api/v1/ingest", json={"repo_url": "http://127.0.0.1/admin"})
    assert response.status_code == 422


def test_ingestion_endpoint_is_disabled_in_production(monkeypatch) -> None:
    monkeypatch.setattr(route_module.settings, "environment", "production")
    response = client.post(
        "/api/v1/ingest",
        json={"repo_url": "https://github.com/example/project"},
    )
    assert response.status_code == 404


def test_ingestion_status_hides_jobs_in_production(monkeypatch) -> None:
    monkeypatch.setattr(route_module.settings, "environment", "production")
    response = client.get("/api/v1/ingest/a-job")
    assert response.status_code == 404


def test_zip_upload_uses_bounded_async_ingestion_service(monkeypatch) -> None:
    async def fake_enqueue(chunks):
        uploaded = b"".join([chunk async for chunk in chunks])
        assert uploaded == b"zip fixture"
        return {"job_id": "job-zip", "status": "queued", "queued": 1}

    monkeypatch.setattr(route_module, "enqueue_zip_archive", fake_enqueue)
    monkeypatch.setattr(route_module.settings, "environment", "development")
    response = client.post(
        "/api/v1/ingest/archive",
        files={"file": ("source.zip", b"zip fixture", "application/zip")},
    )

    assert response.status_code == 202
    assert response.json() == {"job_id": "job-zip", "status": "queued", "queued": 1}


def test_zip_upload_is_disabled_in_production(monkeypatch) -> None:
    monkeypatch.setattr(route_module.settings, "environment", "production")
    response = client.post(
        "/api/v1/ingest/archive",
        files={"file": ("source.zip", b"zip fixture", "application/zip")},
    )
    assert response.status_code == 404
