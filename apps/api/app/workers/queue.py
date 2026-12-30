from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

import aio_pika
from aio_pika.abc import AbstractExchange, AbstractIncomingMessage

from app.core.config import settings
from app.core.metrics import metrics

logger = logging.getLogger(__name__)
INGESTION_QUEUE = "ingestion.jobs"
INGESTION_RETRY_QUEUE = "ingestion.retry"
INGESTION_DEAD_QUEUE = "ingestion.dead"
MAX_RETRIES = 3
RETRY_BASE_DELAY_MS = 1_000
MAX_RETRY_DELAY_MS = 30_000
_consumer_ready = False
JobHandler = Callable[[str], Awaitable[None]]
FailureHandler = Callable[[str, str, bool], Awaitable[None]]


def is_consumer_ready() -> bool:
    return _consumer_ready


async def _declare_topology(channel: aio_pika.abc.AbstractChannel) -> None:
    await channel.declare_queue(
        INGESTION_DEAD_QUEUE,
        durable=True,
    )
    await channel.declare_queue(
        INGESTION_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": INGESTION_DEAD_QUEUE,
        },
    )
    await channel.declare_queue(
        INGESTION_RETRY_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": INGESTION_QUEUE,
        },
    )


async def publish_ingestion_job(job_id: str) -> None:
    try:
        uuid.UUID(job_id)
    except ValueError as error:
        raise ValueError("Ingestion job IDs must be UUIDs") from error
    connection = await aio_pika.connect_robust(settings.rabbitmq_url)
    try:
        channel = await connection.channel()
        await _declare_topology(channel)
        await channel.default_exchange.publish(
            aio_pika.Message(
                body=json.dumps({"job_id": job_id}).encode("utf-8"),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                headers={"x-retry-count": 0},
            ),
            routing_key=INGESTION_QUEUE,
        )
        metrics.increment(
            "ingestion_queue_messages_total",
            labels={"result": "published"},
        )
    finally:
        await connection.close()


async def _mark_job_failure(
    handler: FailureHandler,
    job_id: str,
    error_code: str,
    terminal: bool,
) -> None:
    try:
        await handler(job_id, error_code, terminal)
    except Exception:
        logger.error("Could not persist ingestion failure state for job %s", job_id)


async def _handle_message(
    message: AbstractIncomingMessage,
    handler: JobHandler,
    failure_handler: FailureHandler,
    retry_exchange: AbstractExchange,
) -> None:
    try:
        decoded: Any = json.loads(message.body)
        job_id = decoded.get("job_id") if isinstance(decoded, dict) else None
        if not isinstance(job_id, str):
            raise ValueError("Invalid ingestion message")
        uuid.UUID(job_id)
    except (ValueError, json.JSONDecodeError, AttributeError):
        await message.reject(requeue=False)
        return

    retry_count = message.headers.get("x-retry-count", 0) if message.headers else 0
    if not isinstance(retry_count, int) or retry_count < 0:
        retry_count = 0
    attempt_started = time.perf_counter()
    try:
        await handler(job_id)
    except ValueError:
        metrics.observe(
            "ingestion_job_duration_seconds",
            time.perf_counter() - attempt_started,
            labels={"outcome": "invalid"},
        )
        await _mark_job_failure(failure_handler, job_id, "invalid_source", True)
        await message.reject(requeue=False)
    except Exception as error:
        outcome = "retry" if retry_count < MAX_RETRIES else "dead_letter"
        metrics.observe(
            "ingestion_job_duration_seconds",
            time.perf_counter() - attempt_started,
            labels={"outcome": outcome},
        )
        if retry_count < MAX_RETRIES:
            await _mark_job_failure(failure_handler, job_id, "ingestion_retry", False)
            retry_delay_ms = min(
                RETRY_BASE_DELAY_MS * (2**retry_count),
                MAX_RETRY_DELAY_MS,
            )
            await retry_exchange.publish(
                aio_pika.Message(
                    body=message.body,
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    headers={"x-retry-count": retry_count + 1},
                    expiration=retry_delay_ms / 1000,
                ),
                routing_key=INGESTION_RETRY_QUEUE,
            )
            await message.ack()
            metrics.increment(
                "ingestion_queue_messages_total",
                labels={"result": "retry_scheduled"},
            )
            logger.warning(
                "Ingestion job %s failed; retry scheduled (%s)",
                job_id,
                type(error).__name__,
            )
        else:
            await _mark_job_failure(failure_handler, job_id, "retry_limit_exceeded", True)
            await message.reject(requeue=False)
            metrics.increment(
                "ingestion_queue_messages_total",
                labels={"result": "dead_lettered"},
            )
            logger.error(
                "Ingestion job %s failed after bounded retries (%s)",
                job_id,
                type(error).__name__,
            )
    else:
        metrics.observe(
            "ingestion_job_duration_seconds",
            time.perf_counter() - attempt_started,
            labels={"outcome": "success"},
        )
        await message.ack()


async def run_ingestion_consumer(
    handler: JobHandler,
    failure_handler: FailureHandler,
) -> None:
    global _consumer_ready
    delay_seconds = 1.0
    while True:
        try:
            connection = await aio_pika.connect_robust(settings.rabbitmq_url)
            try:
                channel = await connection.channel()
                await channel.set_qos(prefetch_count=1)
                await _declare_topology(channel)
                retry_exchange = await channel.get_exchange("", ensure=False)
                queue = await channel.get_queue(INGESTION_QUEUE, ensure=True)
                _consumer_ready = True
                async with queue.iterator() as iterator:
                    async for message in iterator:
                        await _handle_message(message, handler, failure_handler, retry_exchange)
            finally:
                _consumer_ready = False
                await connection.close()
            delay_seconds = 1.0
        except asyncio.CancelledError:
            _consumer_ready = False
            raise
        except Exception as error:
            _consumer_ready = False
            logger.error("Ingestion queue unavailable (%s)", type(error).__name__)
            await asyncio.sleep(delay_seconds)
            delay_seconds = min(delay_seconds * 2, 30)


async def cancel_consumer(task: asyncio.Task[None]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
