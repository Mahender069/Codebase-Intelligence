from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from app.agent.graph import stream_agent
from app.agent.runtime import AgentRuntime, RuntimeUsage
from app.agent.tools import AgentToolGateway
from app.agent.types import AgentState, MemoryMessage
from app.core.metrics import metrics
from app.db.session import AsyncSessionLocal
from app.repositories.conversation import finish_chat_turn, start_chat_turn

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChatTurn:
    conversation_id: str
    trace_id: str
    memory: list[MemoryMessage]


async def begin_chat_turn(
    *,
    tenant_id: str,
    repository_id: str,
    question: str,
    conversation_id: str | None,
) -> ChatTurn:
    async with AsyncSessionLocal() as session:
        stored_conversation_id, trace_id, memory = await start_chat_turn(
            session,
            tenant_id=tenant_id,
            repository_id=repository_id,
            question=question,
            conversation_id=conversation_id,
        )
    return ChatTurn(stored_conversation_id, trace_id, memory)


async def stream_chat_events(
    turn: ChatTurn,
    *,
    runtime: AgentRuntime,
    tools: AgentToolGateway,
    tenant_id: str,
    repository_id: str,
    question: str,
) -> AsyncIterator[dict[str, Any]]:
    started = time.perf_counter()
    final_state: AgentState | None = None
    begin_usage = getattr(runtime, "begin_usage", None)
    if callable(begin_usage):
        begin_usage()
    try:
        async for event in stream_agent(
            runtime,
            tools,
            tenant_id=tenant_id,
            repository_id=repository_id,
            question=question,
            memory=turn.memory,
        ):
            if event.node == "complete":
                final_state = event.state
                continue
            yield {
                "event": "progress",
                "data": {
                    "node": event.node,
                    "step": event.step_count,
                    "tool": event.tool,
                },
            }
        if final_state is None:
            raise RuntimeError("Agent graph completed without a final state")
        status = "insufficient" if final_state.get("insufficient") else "completed"
        usage = _runtime_usage(runtime)
        assistant_message_id = await _finish_turn(
            turn,
            tenant_id,
            final_state,
            status,
            started,
            usage=usage,
        )
        evidence_by_id = {item.evidence_id: item for item in final_state.get("evidence", [])}
        citations = [
            evidence_by_id[item].model_dump(mode="json")
            for item in final_state.get("citation_ids", [])
            if item in evidence_by_id
        ]
        yield {
            "event": "answer",
            "data": {
                "message_id": assistant_message_id,
                "answer": final_state.get("answer", ""),
                "citations": citations,
                "insufficient": bool(final_state.get("insufficient")),
                "usage": {
                    "provider": usage.provider if usage else None,
                    "model": usage.model if usage else None,
                    "input_tokens": usage.input_tokens if usage else None,
                    "output_tokens": usage.output_tokens if usage else None,
                    "cost_usd": usage.cost_usd if usage else None,
                },
            },
        }
        yield {
            "event": "complete",
            "data": {
                "conversation_id": turn.conversation_id,
                "trace_id": turn.trace_id,
                "status": status,
            },
        }
    except asyncio.CancelledError:
        await _finish_turn(
            turn,
            tenant_id,
            final_state,
            "cancelled",
            started,
            usage=_runtime_usage(runtime),
        )
        raise
    except Exception as error:
        await _finish_turn(
            turn,
            tenant_id,
            final_state,
            "failed",
            started,
            usage=_runtime_usage(runtime),
        )
        logger.error("Agent stream failed (%s): %s", type(error).__name__, error)
        yield {
            "event": "error",
            "data": {
                "code": "agent_execution_failed",
                "message": "The agent could not complete this request.",
                "trace_id": turn.trace_id,
            },
        }


async def _finish_turn(
    turn: ChatTurn,
    tenant_id: str,
    state: AgentState | None,
    status: str,
    started: float,
    *,
    usage: RuntimeUsage | None = None,
) -> str | None:
    elapsed = time.perf_counter() - started
    async with AsyncSessionLocal() as session:
        message_id = await finish_chat_turn(
            session,
            conversation_id=turn.conversation_id,
            trace_id=turn.trace_id,
            tenant_id=tenant_id,
            state=state,
            status=status,
            elapsed_ms=elapsed * 1000,
            usage=usage,
        )
    metrics.increment("agent_chat_turns_total", labels={"status": status})
    metrics.observe("agent_chat_turn_duration_seconds", elapsed)
    return message_id


def _runtime_usage(runtime: AgentRuntime) -> RuntimeUsage | None:
    snapshot = getattr(runtime, "usage_snapshot", None)
    if not callable(snapshot):
        return None
    value = snapshot()
    if isinstance(value, RuntimeUsage):
        return value
    return None
