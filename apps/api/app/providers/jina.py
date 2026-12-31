from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from app.core.config import Settings
from app.core.metrics import metrics
from app.providers.errors import ProviderError

API_ROOT = "https://api.jina.ai/v1"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
EMBEDDING_BATCH_SIZE = 64


class JinaProviderError(ProviderError):
    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        metrics.increment("provider_errors_total", labels={"provider": "jina"})


class JinaEmbeddingProvider:
    provider_name = "jina"

    def __init__(
        self,
        config: Settings,
        *,
        embedding_model: str = "jina-code-embeddings-0.5b",
        embedding_dimensions: int = 896,
        timeout_seconds: float = 45,
        max_attempts: int = 3,
    ) -> None:
        if not config.jina_api_key:
            raise JinaProviderError("JINA_API_KEY is not configured")
        self._api_key = config.jina_api_key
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
                {
                    "model": self.embedding_model,
                    "task": "nl2code.passage",
                    "input": batch,
                }
            )
            data = response.get("data")
            if not isinstance(data, list) or len(data) != len(batch):
                raise JinaProviderError("Jina returned an incomplete embedding batch")
            ordered: list[list[float] | None] = [None] * len(batch)
            for item in data:
                if not isinstance(item, dict):
                    raise JinaProviderError("Jina returned a malformed embedding")
                index = item.get("index")
                values = item.get("embedding")
                if (
                    not isinstance(index, int)
                    or isinstance(index, bool)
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
                    raise JinaProviderError("Jina returned an embedding with invalid dimensions")
                ordered[index] = [float(value) for value in values]
            if any(vector is None for vector in ordered):
                raise JinaProviderError("Jina returned an incomplete embedding batch")
            vectors.extend(vector for vector in ordered if vector is not None)
            usage = response.get("usage")
            tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
            if isinstance(tokens, bool) or not isinstance(tokens, int):
                usage_known = False
            elif usage_known:
                total_tokens += tokens
        return vectors, total_tokens if usage_known else None

    async def _request(self, body: Mapping[str, Any]) -> dict[str, Any]:
        timeout = httpx.Timeout(self.timeout_seconds)
        for attempt in range(self.max_attempts):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(
                        f"{API_ROOT}/embeddings",
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        json=body,
                    )
                if (
                    response.status_code in RETRYABLE_STATUS_CODES
                    and attempt + 1 < self.max_attempts
                ):
                    await asyncio.sleep(min(2**attempt, 8))
                    continue
                response.raise_for_status()
                result: Any = response.json()
                if not isinstance(result, dict):
                    raise JinaProviderError("Jina returned a non-object response")
                return result
            except httpx.TimeoutException as error:
                if attempt + 1 >= self.max_attempts:
                    raise JinaProviderError("Jina request timed out") from error
                await asyncio.sleep(min(2**attempt, 8))
            except httpx.HTTPStatusError as error:
                raise JinaProviderError(
                    f"Jina request failed with HTTP {error.response.status_code}"
                ) from error
            except httpx.RequestError as error:
                if attempt + 1 >= self.max_attempts:
                    raise JinaProviderError("Jina request failed") from error
                await asyncio.sleep(min(2**attempt, 8))
            except json.JSONDecodeError as error:
                raise JinaProviderError("Jina returned invalid JSON") from error
        raise JinaProviderError("Jina request exhausted retry attempts")
