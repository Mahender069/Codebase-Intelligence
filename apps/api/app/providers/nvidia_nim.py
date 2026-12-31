from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.providers.errors import ProviderError
from app.providers.types import GenerationResult

API_ROOT = "https://integrate.api.nvidia.com/v1"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class NvidiaNimProviderError(ProviderError):
    """A sanitized NVIDIA NIM request failure."""


class NvidiaNimProvider:
    provider_name = "nvidia-nim"

    def __init__(
        self,
        config: Settings,
        *,
        generation_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b",
        timeout_seconds: float = 60,
        max_attempts: int = 2,
    ) -> None:
        if not config.nvidia_nim_api_key:
            raise NvidiaNimProviderError("NVIDIA_NIM_API_KEY is not configured")
        self._api_key = config.nvidia_nim_api_key
        self.generation_model = generation_model
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int = 768,
    ) -> GenerationResult:
        started = time.perf_counter()
        response = await self._request(system_instruction, prompt, max_output_tokens)
        elapsed_ms = (time.perf_counter() - started) * 1000
        text, usage = _extract_completion(response)
        return GenerationResult(
            text=text,
            first_token_ms=elapsed_ms,
            input_tokens=_optional_int(usage.get("prompt_tokens")),
            output_tokens=_optional_int(usage.get("completion_tokens")),
        )

    async def generate_json_stream(self, **kwargs: object) -> GenerationResult:
        return await self.generate_json(**kwargs)  # type: ignore[arg-type]

    async def _request(
        self, system_instruction: str, prompt: str, max_output_tokens: int
    ) -> dict[str, Any]:
        body = {
            "model": self.generation_model,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": max_output_tokens,
            "response_format": {"type": "json_object"},
            "chat_template_kwargs": {"reasoning_effort": "none"},
            "stream": False,
        }
        for attempt in range(self.max_attempts):
            try:
                timeout = httpx.Timeout(self.timeout_seconds)
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(
                        f"{API_ROOT}/chat/completions",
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
                    raise NvidiaNimProviderError("NVIDIA NIM returned a non-object response")
                return result
            except httpx.TimeoutException as error:
                if attempt + 1 >= self.max_attempts:
                    raise NvidiaNimProviderError("NVIDIA NIM request timed out") from error
                await asyncio.sleep(min(2**attempt, 8))
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in RETRYABLE_STATUS_CODES:
                    raise NvidiaNimProviderError(
                        f"NVIDIA NIM request failed with HTTP {error.response.status_code}"
                    ) from error
                if attempt + 1 >= self.max_attempts:
                    raise NvidiaNimProviderError(
                        "NVIDIA NIM request failed after retries"
                    ) from error
            except httpx.RequestError as error:
                if attempt + 1 >= self.max_attempts:
                    raise NvidiaNimProviderError("NVIDIA NIM request failed") from error
                await asyncio.sleep(min(2**attempt, 8))
            except json.JSONDecodeError as error:
                raise NvidiaNimProviderError("NVIDIA NIM returned invalid JSON") from error
        raise NvidiaNimProviderError("NVIDIA NIM request exhausted retry attempts")


def _extract_completion(response: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise NvidiaNimProviderError("NVIDIA NIM returned no completion choices")
    message = choices[0].get("message")
    text = message.get("content") if isinstance(message, dict) else None
    if not isinstance(text, str) or not text:
        raise NvidiaNimProviderError("NVIDIA NIM returned an empty generation")
    usage = response.get("usage")
    return text, usage if isinstance(usage, dict) else {}


def _optional_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
