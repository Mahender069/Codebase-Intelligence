from __future__ import annotations

DEFAULT_TIMEOUT_SECONDS = 12
MAX_RETRIES = 3
EMBEDDING_DIMENSIONS = 1024
PRIMARY_PROVIDER = "gemini"
FALLBACK_PROVIDER = "mistral"


def retry_delay_seconds(attempt: int) -> int:
    """Return a capped exponential delay for a zero-based retry attempt."""
    return min(2**attempt, 30)


def embedding_is_valid(vector: list[float]) -> bool:
    return len(vector) == EMBEDDING_DIMENSIONS
