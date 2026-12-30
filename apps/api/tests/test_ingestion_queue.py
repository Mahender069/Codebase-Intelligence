from __future__ import annotations

from typing import Any

import pytest

from app.workers import queue


class FakeExchange:
    def __init__(self) -> None:
        self.messages: list[tuple[Any, str]] = []

    async def publish(self, message: Any, *, routing_key: str) -> None:
        self.messages.append((message, routing_key))


class FakeChannel:
    def __init__(self) -> None:
        self.default_exchange = FakeExchange()

    async def get_exchange(self, _name: str, *, ensure: bool = True) -> FakeExchange:
        assert not ensure
        return self.default_exchange


class FakeMessage:
    def __init__(self, body: bytes, headers: dict[str, int] | None = None) -> None:
        self.body = body
        self.headers = headers or {}
        self.channel = FakeChannel()
        self.acked = False
        self.rejected = False
        self.requeue: bool | None = None

    async def ack(self) -> None:
        self.acked = True

    async def reject(self, *, requeue: bool = False) -> None:
        self.rejected = True
        self.requeue = requeue


@pytest.mark.asyncio
async def test_failed_job_is_retried_with_bounded_attempt_header(monkeypatch) -> None:
    monkeypatch.setattr(queue.aio_pika, "Message", lambda **kwargs: kwargs)
    message = FakeMessage(b'{"job_id":"5b292e1b-97cf-40b8-b75f-2a7fce0d0956"}')
    failure_events: list[tuple[str, str, bool]] = []

    async def fail(_job_id: str) -> None:
        raise RuntimeError("provider-free ingestion test failure")

    async def on_failure(job_id: str, code: str, terminal: bool) -> None:
        failure_events.append((job_id, code, terminal))

    await queue._handle_message(message, fail, on_failure, message.channel.default_exchange)

    assert message.acked
    assert not message.rejected
    assert message.channel.default_exchange.messages[0][1] == queue.INGESTION_RETRY_QUEUE
    assert message.channel.default_exchange.messages[0][0]["headers"] == {"x-retry-count": 1}
    assert message.channel.default_exchange.messages[0][0]["expiration"] == 1.0
    assert failure_events == [("5b292e1b-97cf-40b8-b75f-2a7fce0d0956", "ingestion_retry", False)]


@pytest.mark.asyncio
async def test_retry_limit_routes_message_to_dead_letter_queue(monkeypatch) -> None:
    monkeypatch.setattr(queue, "MAX_RETRIES", 1)
    message = FakeMessage(
        b'{"job_id":"5b292e1b-97cf-40b8-b75f-2a7fce0d0956"}',
        {"x-retry-count": 1},
    )
    failure_events: list[tuple[str, str, bool]] = []

    async def fail(_job_id: str) -> None:
        raise RuntimeError("test")

    async def on_failure(job_id: str, code: str, terminal: bool) -> None:
        failure_events.append((job_id, code, terminal))

    await queue._handle_message(message, fail, on_failure, message.channel.default_exchange)

    assert message.rejected
    assert message.requeue is False
    assert failure_events == [
        ("5b292e1b-97cf-40b8-b75f-2a7fce0d0956", "retry_limit_exceeded", True)
    ]


@pytest.mark.asyncio
async def test_invalid_source_fails_without_retry() -> None:
    message = FakeMessage(b'{"job_id":"5b292e1b-97cf-40b8-b75f-2a7fce0d0956"}')
    failure_events: list[tuple[str, str, bool]] = []

    async def fail(_job_id: str) -> None:
        raise ValueError("invalid archive")

    async def on_failure(job_id: str, code: str, terminal: bool) -> None:
        failure_events.append((job_id, code, terminal))

    await queue._handle_message(message, fail, on_failure, message.channel.default_exchange)

    assert message.rejected
    assert failure_events == [("5b292e1b-97cf-40b8-b75f-2a7fce0d0956", "invalid_source", True)]
