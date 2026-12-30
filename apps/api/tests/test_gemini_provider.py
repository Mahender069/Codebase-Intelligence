from __future__ import annotations

import httpx

from app.providers.gemini import MAX_RETRY_DELAY_SECONDS, _retry_delay_seconds


def test_retry_delay_uses_provider_retry_info() -> None:
    response = httpx.Response(
        429,
        json={
            "error": {
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "28s"}
                ]
            }
        },
    )

    assert _retry_delay_seconds(response) == 29.0


def test_retry_delay_is_capped_and_ignores_invalid_values() -> None:
    capped = httpx.Response(
        429,
        json={"error": {"details": [{"retryDelay": "999s"}]}},
    )
    malformed = httpx.Response(
        429,
        json={"error": {"details": [{"retryDelay": "later"}]}},
    )

    assert _retry_delay_seconds(capped) == MAX_RETRY_DELAY_SECONDS
    assert _retry_delay_seconds(malformed) is None
    assert _retry_delay_seconds(httpx.Response(429, content=b"not json")) is None
