from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.v1 import router as route_module
from app.main import app
from app.services.evaluation_rag import EvaluationAnswer

client = TestClient(app)


def test_fixture_index_route_returns_embedding_metadata(monkeypatch) -> None:
    async def fake_index() -> dict[str, object]:
        return {
            "status": "indexed",
            "repository": "fixture-codebase",
            "chunk_count": 7,
            "embedding_model": "test-embed",
            "embedding_dimensions": 768,
            "embedding_tokens": 40,
            "indexing_ms": 15.0,
            "estimated_cost_usd": None,
        }

    monkeypatch.setattr(route_module, "index_fixture", fake_index)
    monkeypatch.setattr(route_module.settings, "environment", "development")
    response = client.post("/api/v1/evaluation/index-fixture", json={})
    assert response.status_code == 200
    assert response.json()["embedding_dimensions"] == 768
    assert response.json()["chunk_count"] == 7


def test_fixture_index_route_is_disabled_in_production(monkeypatch) -> None:
    monkeypatch.setattr(route_module.settings, "environment", "production")
    response = client.post("/api/v1/evaluation/index-fixture", json={})
    assert response.status_code == 404


def test_fixture_query_route_is_disabled_in_production(monkeypatch) -> None:
    monkeypatch.setattr(route_module.settings, "environment", "production")
    response = client.post(
        "/api/v1/query",
        json={"query": "What timeout is configured?", "repo_url": "fixture-codebase"},
    )
    assert response.status_code == 404


def test_fixture_query_returns_ranked_evidence_and_citations(monkeypatch) -> None:
    async def fake_answer(_question: str) -> EvaluationAnswer:
        return EvaluationAnswer(
            answer="The default timeout is 12 seconds.",
            retrieved_chunks=(
                {
                    "id": "chunk-1",
                    "path": "app/config.py",
                    "start_line": 3,
                    "end_line": 3,
                    "content": "DEFAULT_TIMEOUT_SECONDS = 12",
                    "score": 0.9,
                },
            ),
            citations=({"path": "app/config.py", "start_line": 3, "end_line": 3},),
            embedding_model="test-embedding",
            embedding_dimensions=768,
            generation_model="test-generation",
            first_token_ms=12.0,
            input_tokens=25,
            output_tokens=8,
            embedding_tokens=5,
            estimated_cost_usd=None,
        )

    monkeypatch.setattr(route_module, "answer_fixture_question", fake_answer)
    response = client.post(
        "/api/v1/query",
        json={"query": "What timeout is configured?", "repo_url": "fixture-codebase"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["retrievedChunks"][0]["path"] == "app/config.py"
    assert body["citations"] == [{"path": "app/config.py", "start_line": 3, "end_line": 3}]
    assert body["first_token_ms"] == 12.0
    assert body["usage"]["input_tokens"] == 25
    assert body["models"]["embedding_dimensions"] == 768


def test_fixture_query_refuses_other_repositories() -> None:
    response = client.post(
        "/api/v1/query",
        json={"query": "What is in this repo?", "repo_url": "unindexed-repo"},
    )
    assert response.status_code == 404
