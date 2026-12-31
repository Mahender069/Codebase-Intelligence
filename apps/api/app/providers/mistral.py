from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from app.core.config import Settings, settings
from app.core.metrics import metrics
from app.providers.errors import ProviderError
from app.providers.jina import JinaEmbeddingProvider
from app.providers.local import LocalHashEmbeddingProvider

API_ROOT = "https://api.mistral.ai/v1"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_DELAY_SECONDS = 65.0
EMBEDDING_BATCH_SIZE = 64


class MistralProviderError(ProviderError):
    """A sanitized Mistral request failure that never includes credentials or source text."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        metrics.increment("provider_errors_total", labels={"provider": "mistral"})


class MistralEmbeddingProvider:
    provider_name = "mistral"

    def __init__(
        self,
        config: Settings,
        *,
        embedding_model: str = "mistral-embed",
        embedding_dimensions: int = 1024,
        timeout_seconds: float = 45,
        max_attempts: int = 3,
    ) -> None:
        if not config.mistral_api_key:
            raise MistralProviderError("MISTRAL_API_KEY is not configured")
        self._api_key = config.mistral_api_key
        self.embedding_model = embedding_model
        self.embedding_dimensions = embedding_dimensions
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts

    async def embed_texts(self, texts: Sequence[str]) -> tuple[list[list[float]], int | None]:
        if not texts:
            return [], 0
        vectors: list[list[float]] = []
        total_tokens = 0
        usage_known = True
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            batch = list(texts[start : start + EMBEDDING_BATCH_SIZE])
            response = await self._request(
                "POST",
                "/embeddings",
                {"model": self.embedding_model, "input": batch},
            )
            data = response.get("data")
            if not isinstance(data, list) or len(data) != len(batch):
                raise MistralProviderError("Mistral returned an incomplete embedding batch")
            ordered: list[list[float] | None] = [None] * len(batch)
            for item in data:
                if not isinstance(item, dict):
                    raise MistralProviderError("Mistral returned a malformed embedding")
                index = item.get("index")
                values = item.get("embedding")
                if (
                    isinstance(index, bool)
                    or not isinstance(index, int)
                    or not 0 <= index < len(batch)
                    or ordered[index] is not None
                    or not isinstance(values, list)
                    or len(values) != self.embedding_dimensions
                    or any(
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or not math.isfinite(value)
                        for value in values
                    )
                ):
                    raise MistralProviderError(
                        "Mistral returned an embedding with invalid dimensions"
                    )
                ordered[index] = [float(value) for value in values]
            if any(vector is None for vector in ordered):
                raise MistralProviderError("Mistral returned an incomplete embedding batch")
            vectors.extend(vector for vector in ordered if vector is not None)
            usage = response.get("usage")
            prompt_tokens = usage.get("prompt_tokens") if isinstance(usage, dict) else None
            if isinstance(prompt_tokens, bool) or not isinstance(prompt_tokens, int):
                usage_known = False
            elif usage_known:
                total_tokens += prompt_tokens
        return vectors, total_tokens if usage_known else None

    async def _request(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any],
    ) -> dict[str, Any]:
        timeout = httpx.Timeout(self.timeout_seconds)
        for attempt in range(self.max_attempts):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.request(
                        method,
                        f"{API_ROOT}{path}",
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        json=body,
                    )
                if (
                    response.status_code in RETRYABLE_STATUS_CODES
                    and attempt + 1 < self.max_attempts
                ):
                    await asyncio.sleep(_retry_delay_seconds(response) or min(2**attempt, 8))
                    continue
                response.raise_for_status()
                result: Any = response.json()
                if not isinstance(result, dict):
                    raise MistralProviderError("Mistral returned a non-object response")
                return result
            except httpx.TimeoutException as error:
                if attempt + 1 >= self.max_attempts:
                    raise MistralProviderError("Mistral request timed out") from error
                await asyncio.sleep(min(2**attempt, 8))
            except httpx.HTTPStatusError as error:
                raise MistralProviderError(
                    f"Mistral request failed with HTTP {error.response.status_code}"
                ) from error
            except httpx.RequestError as error:
                if attempt + 1 >= self.max_attempts:
                    raise MistralProviderError("Mistral request failed") from error
                await asyncio.sleep(min(2**attempt, 8))
            except json.JSONDecodeError as error:
                raise MistralProviderError("Mistral returned invalid JSON") from error
        raise MistralProviderError("Mistral request exhausted retry attempts")


def build_embedding_provider(
    config: Settings = settings,
) -> MistralEmbeddingProvider | JinaEmbeddingProvider | LocalHashEmbeddingProvider | None:
    provider_name = (config.embedding_provider or "mistral").strip().casefold()
    if provider_name == "local":
        return LocalHashEmbeddingProvider(
            embedding_model=config.local_embedding_model,
            embedding_dimensions=config.local_embedding_dimensions,
        )
    if provider_name == "jina":
        if not config.jina_api_key:
            return None
        return JinaEmbeddingProvider(
            config,
            embedding_model=config.jina_embedding_model,
            embedding_dimensions=config.jina_embedding_dimensions,
            timeout_seconds=config.jina_timeout_seconds,
            max_attempts=config.jina_max_attempts,
        )
    if provider_name != "mistral":
        raise ValueError(f"Unsupported EMBEDDING_PROVIDER: {config.embedding_provider!r}")
    if not config.mistral_api_key:
        return None
    return MistralEmbeddingProvider(
        config,
        embedding_model=config.mistral_embedding_model,
        embedding_dimensions=config.mistral_embedding_dimensions,
        timeout_seconds=config.mistral_timeout_seconds,
        max_attempts=config.mistral_max_attempts,
    )


def _retry_delay_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    if seconds < 0:
        return None
    return min(seconds + 1, MAX_RETRY_DELAY_SECONDS)
