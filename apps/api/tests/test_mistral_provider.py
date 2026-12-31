from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.core.config import Settings
from app.providers import mistral
from app.providers.mistral import (
    MAX_RETRY_DELAY_SECONDS,
    MistralEmbeddingProvider,
    MistralProviderError,
    _retry_delay_seconds,
    build_embedding_provider,
)


class StubResponse:
    def __init__(
        self,
        payload: dict[str, Any],
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://api.mistral.ai/v1/embeddings")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("request failed", request=request, response=response)

    def json(self) -> dict[str, Any]:
        return self._payload


class StubClient:
    def __init__(self, responses: list[StubResponse], calls: list[dict[str, Any]]) -> None:
        self._responses = responses
        self._calls = calls

    async def __aenter__(self) -> "StubClient":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
    ) -> StubResponse:
        self._calls.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "body": json,
            }
        )
        return self._responses.pop(0)


def _install_client(
    monkeypatch: pytest.MonkeyPatch,
    responses: list[StubResponse],
    calls: list[dict[str, Any]],
) -> None:
    def factory(*args: object, **kwargs: object) -> StubClient:
        del args, kwargs
        return StubClient(responses, calls)

    monkeypatch.setattr(mistral.httpx, "AsyncClient", factory)


@pytest.mark.asyncio
async def test_embed_texts_preserves_index_order_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _install_client(
        monkeypatch,
        [
            StubResponse(
                {
                    "data": [
                        {"index": 1, "embedding": [0.0, 1.0, 2.0, 3.0]},
                        {"index": 0, "embedding": [4.0, 5.0, 6.0, 7.0]},
                    ],
                    "usage": {"prompt_tokens": 12},
                }
            )
        ],
        calls,
    )
    provider = MistralEmbeddingProvider(
        Settings(mistral_api_key="test-key"),
        embedding_dimensions=4,
    )

    vectors, tokens = await provider.embed_texts(["first", "second"])

    assert vectors == [[4.0, 5.0, 6.0, 7.0], [0.0, 1.0, 2.0, 3.0]]
    assert tokens == 12
    assert calls == [
        {
            "method": "POST",
            "url": "https://api.mistral.ai/v1/embeddings",
            "headers": {"Authorization": "Bearer test-key"},
            "body": {"model": "mistral-embed", "input": ["first", "second"]},
        }
    ]


@pytest.mark.asyncio
async def test_embed_texts_rejects_invalid_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _install_client(
        monkeypatch,
        [StubResponse({"data": [{"index": 0, "embedding": [1.0, 2.0]}]})],
        calls,
    )
    provider = MistralEmbeddingProvider(
        Settings(mistral_api_key="test-key"),
        embedding_dimensions=4,
    )

    with pytest.raises(MistralProviderError, match="invalid dimensions"):
        await provider.embed_texts(["source"])


def test_build_embedding_provider_requires_key_and_uses_configured_model() -> None:
    assert build_embedding_provider(
        Settings(embedding_provider="mistral", mistral_api_key=None)
    ) is None

    provider = build_embedding_provider(
        Settings(
            embedding_provider="mistral",
            mistral_api_key="test-key",
            mistral_embedding_model="mistral-test-embed",
            mistral_embedding_dimensions=1024,
        )
    )
    assert provider is not None
    assert provider.embedding_model == "mistral-test-embed"
    assert provider.embedding_dimensions == 1024


def test_retry_delay_uses_capped_retry_after_header() -> None:
    assert _retry_delay_seconds(httpx.Response(429, headers={"retry-after": "7"})) == 8.0
    assert (
        _retry_delay_seconds(httpx.Response(429, headers={"retry-after": "999"}))
        == MAX_RETRY_DELAY_SECONDS
    )
    assert _retry_delay_seconds(httpx.Response(429)) is None
