from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings
from app.core.metrics import metrics

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_DELAY_SECONDS = 65.0


class GeminiProviderError(RuntimeError):
    """A sanitized Gemini request failure that never includes credentials or source text."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        metrics.increment("provider_errors_total", labels={"provider": "gemini"})


@dataclass(frozen=True)
class GenerationResult:
    text: str
    first_token_ms: float | None
    input_tokens: int | None
    output_tokens: int | None


class GeminiProvider:
    def __init__(
        self,
        settings: Settings,
        *,
        generation_model: str = "gemini-3-flash-preview",
        timeout_seconds: float = 45,
        max_attempts: int = 3,
    ) -> None:
        if not settings.gemini_api_key:
            raise GeminiProviderError("GEMINI_API_KEY is not configured")
        self._api_key = settings.gemini_api_key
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
        body = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": max_output_tokens,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 0},
            },
        }
        started = time.perf_counter()
        response = await self._request(
            "POST",
            f"/models/{self.generation_model}:generateContent",
            body,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        candidates = response.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise GeminiProviderError("Gemini returned no generation candidates")
        if candidates[0].get("finishReason") == "MAX_TOKENS":
            raise GeminiProviderError("Gemini generation hit the output token limit")
        content = candidates[0].get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        text = (
            "".join(
                part["text"]
                for part in parts
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
            if isinstance(parts, list)
            else ""
        )
        if not text:
            raise GeminiProviderError("Gemini returned an empty generation")
        usage = response.get("usageMetadata")
        usage_data = usage if isinstance(usage, dict) else {}
        return GenerationResult(
            text=text,
            first_token_ms=elapsed_ms,
            input_tokens=_optional_int(usage_data.get("promptTokenCount")),
            output_tokens=_optional_int(usage_data.get("candidatesTokenCount")),
        )

    async def generate_json_stream(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int = 768,
    ) -> GenerationResult:
        body = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": max_output_tokens,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 0},
            },
        }
        text_parts: list[str] = []
        first_token_ms: float | None = None
        final_usage: Mapping[str, Any] = {}
        started = time.perf_counter()
        for attempt in range(self.max_attempts):
            retry = False
            try:
                timeout = httpx.Timeout(self.timeout_seconds)
                async with httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream(
                        "POST",
                        f"{API_ROOT}/models/{self.generation_model}:streamGenerateContent",
                        params={"alt": "sse"},
                        headers={"x-goog-api-key": self._api_key},
                        json=body,
                    ) as response:
                        if (
                            response.status_code in RETRYABLE_STATUS_CODES
                            and attempt + 1 < self.max_attempts
                        ):
                            retry = True
                            await response.aread()
                            await asyncio.sleep(
                                _retry_delay_seconds(response) or min(2**attempt, 8)
                            )
                        else:
                            response.raise_for_status()
                            async for event_data in _sse_data(response.aiter_lines()):
                                try:
                                    event = json.loads(event_data)
                                except json.JSONDecodeError as error:
                                    raise GeminiProviderError(
                                        "Gemini returned malformed streaming JSON"
                                    ) from error
                                candidates = event.get("candidates")
                                if isinstance(candidates, list) and candidates:
                                    content = candidates[0].get("content")
                                    parts = (
                                        content.get("parts") if isinstance(content, dict) else None
                                    )
                                    if isinstance(parts, list):
                                        for part in parts:
                                            part_text = (
                                                part.get("text") if isinstance(part, dict) else None
                                            )
                                            if isinstance(part_text, str) and part_text:
                                                if first_token_ms is None:
                                                    first_token_ms = (
                                                        time.perf_counter() - started
                                                    ) * 1000
                                                text_parts.append(part_text)
                                usage = event.get("usageMetadata")
                                if isinstance(usage, dict):
                                    final_usage = usage
                if retry:
                    continue
                break
            except httpx.TimeoutException as error:
                if text_parts:
                    raise GeminiProviderError(
                        "Gemini streaming request failed after partial output"
                    ) from error
                if attempt + 1 >= self.max_attempts:
                    raise GeminiProviderError("Gemini streaming request timed out") from error
                await asyncio.sleep(min(2**attempt, 8))
            except httpx.HTTPStatusError as error:
                raise GeminiProviderError(
                    f"Gemini streaming request failed with HTTP {error.response.status_code}"
                ) from error
            except httpx.RequestError as error:
                if text_parts:
                    raise GeminiProviderError(
                        "Gemini streaming request failed after partial output"
                    ) from error
                if attempt + 1 >= self.max_attempts:
                    raise GeminiProviderError("Gemini streaming request failed") from error
                await asyncio.sleep(min(2**attempt, 8))

        text = "".join(text_parts)
        if not text or first_token_ms is None:
            raise GeminiProviderError("Gemini stream completed without a text token")
        return GenerationResult(
            text=text,
            first_token_ms=first_token_ms,
            input_tokens=_optional_int(final_usage.get("promptTokenCount")),
            output_tokens=_optional_int(final_usage.get("candidatesTokenCount")),
        )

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
                        headers={"x-goog-api-key": self._api_key},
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
                    raise GeminiProviderError("Gemini returned a non-object response")
                return result
            except httpx.TimeoutException as error:
                if attempt + 1 >= self.max_attempts:
                    raise GeminiProviderError("Gemini request timed out") from error
                await asyncio.sleep(min(2**attempt, 8))
            except httpx.HTTPStatusError as error:
                raise GeminiProviderError(
                    f"Gemini request failed with HTTP {error.response.status_code}"
                ) from error
            except httpx.RequestError as error:
                if attempt + 1 >= self.max_attempts:
                    raise GeminiProviderError("Gemini request failed") from error
                await asyncio.sleep(min(2**attempt, 8))
            except json.JSONDecodeError as error:
                raise GeminiProviderError("Gemini returned invalid JSON") from error
        raise GeminiProviderError("Gemini request exhausted retry attempts")


def _retry_delay_seconds(response: httpx.Response) -> float | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if not isinstance(error, dict):
        return None
    details = error.get("details")
    if not isinstance(details, list):
        return None
    for detail in details:
        if not isinstance(detail, dict):
            continue
        retry_delay = detail.get("retryDelay")
        if not isinstance(retry_delay, str) or not retry_delay.endswith("s"):
            continue
        try:
            seconds = float(retry_delay[:-1])
        except ValueError:
            continue
        if seconds < 0:
            continue
        return min(seconds + 1, MAX_RETRY_DELAY_SECONDS)
    return None


async def _sse_data(lines: AsyncIterator[str]) -> AsyncIterator[str]:
    async for line in lines:
        if line.startswith("data:"):
            data = line[5:].strip()
            if data:
                yield data


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value
