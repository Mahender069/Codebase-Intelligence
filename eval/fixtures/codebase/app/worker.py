from __future__ import annotations

MAX_DELIVERY_ATTEMPTS = 4
QUEUE_NAME = "indexing"
DEAD_LETTER_QUEUE = "indexing.dead"


def retry_delay_seconds(attempt: int) -> int:
    return min(2**attempt, 60)


def route_failed_job(delivery_attempts: int) -> str:
    if delivery_attempts >= MAX_DELIVERY_ATTEMPTS:
        return DEAD_LETTER_QUEUE
    return QUEUE_NAME
