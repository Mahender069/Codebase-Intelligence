from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.agent.runtime import AgentRuntime
from app.agent.tools import AgentToolGateway, DatabaseAgentToolGateway
from app.api.dependencies import Principal, require_principal
from app.services.chat import begin_chat_turn, stream_chat_events

router = APIRouter(tags=["agent"])


class ChatRequest(BaseModel):
    repository_id: str = Field(..., min_length=1, max_length=36)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=36)
    query: str = Field(..., min_length=1, max_length=2_000)
    model_config = ConfigDict(extra="forbid")


def _sse(event_id: int, event_name: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return f"id: {event_id}\nevent: {event_name}\ndata: {payload}\n\n"


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> StreamingResponse:
    runtime: AgentRuntime | None = getattr(request.app.state, "agent_runtime", None)
    if runtime is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No agent model provider has been selected",
        )
    tools: AgentToolGateway | None = getattr(request.app.state, "agent_tools", None)
    if tools is None:
        tools = DatabaseAgentToolGateway(getattr(request.app.state, "embedding_provider", None))
    query = payload.query.strip()
    if not query:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="query must not be empty",
        )
    try:
        turn = await begin_chat_turn(
            tenant_id=principal.tenant_id,
            repository_id=payload.repository_id,
            question=query,
            conversation_id=payload.conversation_id,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository or conversation was not found",
        ) from error

    async def events() -> AsyncIterator[str]:
        event_id = 1
        yield _sse(
            event_id,
            "meta",
            {
                "conversation_id": turn.conversation_id,
                "trace_id": turn.trace_id,
            },
        )
        async for event in stream_chat_events(
            turn,
            runtime=runtime,
            tools=tools,
            tenant_id=principal.tenant_id,
            repository_id=payload.repository_id,
            question=query,
        ):
            event_id += 1
            yield _sse(event_id, event["event"], event["data"])

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
